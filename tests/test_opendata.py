"""Occasions from official open data: archives, sources, websites and the people in an imprint."""

import csv
import io
import threading
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.agent.fit import check_fit, is_excluded
from reachpilot.app import create_app
from reachpilot.employers import is_corporation, is_public_body, staff_in
from reachpilot.geo import at_postcode, at_town, bearing, km_between
from reachpilot.homepage import find_homepage, guesses, like, named_in, proves, spelled, split_name
from reachpilot.models import Campaign, Organisation
from reachpilot.occasions import greeting, headline, opener, short
from reachpilot.opendata import CORDIS, NOTICES, NotYet, OpenData, spot
from reachpilot.people import decision_makers, hello, with_titles
from reachpilot.profile import TargetProfile, topics_in, trades_in
from reachpilot.quick import sort_by_topic
from reachpilot.said import in_english
from reachpilot.settings import Settings
from reachpilot.sources import open_data
from reachpilot.sources.base import Candidate
from reachpilot.sources.open_data import NOTICE, AwardSource, CallSource, ResearchSource, buyer_name, deadline_in, nice_name, town
from reachpilot.web.fetcher import Fetcher, about_line, html_to_text

TODAY = date.today()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def packed(tables: dict[str, list[dict]], delimiter: str = ",") -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, rows in tables.items():
            text = io.StringIO()
            if rows:
                w = csv.DictWriter(text, list(rows[0]), delimiter=delimiter)
                w.writeheader()
                w.writerows(rows)
            z.writestr(name, "﻿" + text.getvalue())
    return data.getvalue()


def notices(items: list[dict]) -> bytes:
    """items: ident, form (result | competition), title, cpv, day, buyer, winners [(name, plz, city, size)], value, version."""
    t = {k: [] for k in ("notice", "purpose", "classification", "tender", "noticeResult", "placeOfPerformance", "organisation")}
    for x in items:
        key = {"noticeIdentifier": x["ident"], "noticeVersion": x.get("version", "01")}
        t["notice"].append(key | {"formType": x["form"], "noticeType": "cn", "publicationDate": f"{x['day']}T00:00:00+01:00"})
        t["purpose"].append(key | {"lotIdentifier": "", "title": x["title"], "description": x.get("about", "Mehr dazu im Text.")})
        t["classification"].append(key | {"classificationType": "cpv", "mainClassificationCode": x["cpv"]})
        t["tender"].append(key | {"tenderValue": ""})
        t["noticeResult"].append(key | {"noticeValue": str(x.get("value", ""))})
        t["placeOfPerformance"].append(key | {"placePerformancePostCode": x.get("plz", ""), "placePerformanceCity": ""})
        org = key | {"organisationInternetAddress": "", "organisationNaturalPerson": "", "organisationCountryCode": "DEU"}
        plain = {"organisationPostCode": "34117", "organisationCity": "Kassel", "winnerSize": ""}
        t["organisation"].append(org | plain | {"organisationName": x["buyer"], "organisationRole": "buyer"})
        for name, plz, city, size in x.get("winners", []):
            won = {"organisationPostCode": plz, "organisationCity": city, "winnerSize": size}
            t["organisation"].append(org | won | {"organisationName": name, "organisationRole": "tenderer"})
    return packed({f"{k}.csv": v for k, v in t.items()})


ITEMS = [
    {"ident": "a1", "form": "result", "title": "Alter Titel", "cpv": "45310000", "day": ago(9), "buyer": "Stadt Kassel", "winners": []},
    {
        "ident": "a1",
        "version": "02",
        "form": "result",
        "title": "Elektroarbeiten Grundschule",
        "cpv": "45310000",
        "day": ago(9),
        "buyer": "Stadt Kassel",
        "value": 250000,
        "winners": [("Falk Elektro GmbH", "34123", "KASSEL", "small")],
    },
    {
        "ident": "a2",
        "form": "result",
        "title": "Reinigung der Rathäuser",
        "cpv": "90910000",
        "day": ago(20),
        "buyer": "Landkreis Kassel",
        "value": 90000,
        "winners": [("Riesen Service AG", "34117", "Kassel", "large"), ("Blitz Blank GmbH", "34117", "Kassel", "micro")],
    },
    {
        "ident": "a3",
        "form": "result",
        "title": "Dach",
        "cpv": "45261000",
        "day": ago(3),
        "buyer": "Stadt Kassel",
        "winners": [("Bietergemeinschaft Dach", "34117", "Kassel", "small"), ("Fern Bau GmbH", "80331", "München", "small")],
    },
    {
        "ident": "c1",
        "form": "competition",
        "title": "Malerarbeiten Kita",
        "cpv": "45000000",
        "day": ago(5),
        "buyer": "Landkreis Kassel - Der Kreisausschuss -",
        "about": "Anstrich von sechs Gruppenräumen in den Sommerferien. Mehr steht hier nicht.",
    },
    {"ident": "c2", "form": "competition", "title": "Malerarbeiten Turnhalle", "cpv": "45442100", "day": ago(6), "buyer": "Stadt Kassel"},
    {"ident": "c3", "form": "competition", "title": "Softwarepflege", "cpv": "72000000", "day": ago(6), "buyer": "Stadt Kassel"},
]


@pytest.fixture
def data(tmp_path):
    with respx.mock(assert_all_called=False) as mock:
        month = f"{TODAY:%Y-%m}"
        this = [x for x in ITEMS if x["day"][:7] == month]
        mock.get(NOTICES, params={"pubMonth": month}).mock(return_value=httpx.Response(200, content=notices(this)))
        mock.get(NOTICES).mock(return_value=httpx.Response(200, content=notices([x for x in ITEMS if x["day"][:7] != month])))
        mock.get(CORDIS).mock(return_value=httpx.Response(200, content=projects()))
        yield OpenData(httpx.Client(), tmp_path), mock


def projects() -> bytes:
    def project(ident, acronym, title, days, words=""):
        end = (TODAY + timedelta(days=days)).isoformat()
        return {"id": ident, "acronym": acronym, "title": title, "startDate": "2024-01-01", "endDate": end, "keywords": words}

    def org(project_id, number, name, sme, kind, city="KASSEL", plz="34117", country="DE", role="participant", url=""):
        place = {"street": "MUSTERWEG 3", "postCode": plz, "city": city, "country": country, "geolocation": "48.8,2.3"}
        more = {"organizationURL": url, "SME": sme, "activityType": kind, "role": role, "ecContribution": "100000,5", "endOfParticipation": "false"}
        return {"projectID": project_id, "organisationID": number, "name": name} | place | more

    return packed(
        {
            "project.csv": [
                project("1", "HYDRO", "Hydrogen storage for small towns", 200, "hydrogen; storage"),
                project("2", "OLD", "Finished long ago", -800),
                project("3", "MED", "Speech analysis for heart failure", 900, "medicine"),
            ],
            "organization.csv": [
                org("1", "11", "NORDHESSEN SPEICHER GMBH", "true", "PRC", role="coordinator"),
                org("2", "11", "NORDHESSEN SPEICHER GMBH", "true", "PRC"),
                org("3", "12", "HERZTON GMBH", "true", "PRC"),
                org("1", "13", "UNIVERSITAET KASSEL", "false", "HES"),
                org("1", "14", "Grosswerk AG", "false", "PRC"),
                org("1", "15", "PARIS LAB", "true", "PRC", city="PARIS", plz="75001", country="FR"),
            ],
        },
        ";",
    )


def profile(**more) -> TargetProfile:
    return TargetProfile(**{"mode": "sales", "offer_summary": "Wir beraten Betriebe.", "regions": ["Kassel"], "radius_km": 30} | more)


@respx.mock
def test_a_broken_archive_does_not_stop_the_search(tmp_path):
    this = f"{TODAY:%Y-%m}"
    new = respx.get(NOTICES, params={"pubMonth": this}).mock(return_value=httpx.Response(200, text="not ready yet"))
    old = respx.get(NOTICES).mock(return_value=httpx.Response(200, content=notices(ITEMS)))
    store = OpenData(httpx.Client(), tmp_path)
    assert store.update("notices") and old.called and new.call_count == 1
    assert not store.update("notices") and new.call_count == 1 and store.stale("notices") == [this]  # asked again only after some minutes
    empty = OpenData(httpx.Client(), tmp_path / "other")
    old.mock(return_value=httpx.Response(200, text="not ready yet"))
    with pytest.raises(zipfile.BadZipFile):
        empty.update("notices")


def test_nobody_waits_for_a_download_longer_than_for_a_slow_website(data, monkeypatch):
    """On a slow network the first search of the day took 28 seconds, because the archive of the running month came first."""
    d, mock = data
    source, slow, load = AwardSource(d, httpx.Client()), threading.Event(), d._load
    monkeypatch.setattr(d, "_load", lambda *a: slow.wait(20) and load(*a))
    monkeypatch.setattr(open_data, "ALONE", 0.05)
    with pytest.raises(NotYet) as said:
        source.search_quick(profile(sources=["awards"]), 20)
    assert in_english(str(said.value)).startswith("The official data are being loaded")
    slow.set()
    d.update("notices")  # waits until the other one is ready
    found = source.search_quick(profile(sources=["awards"]), 20)
    assert len(found) == 3 and d.stale("notices") == []

    slow.clear()  # the next day: yesterday's awards are there at once, and the news come next to them
    with d._open() as db:
        db.execute("update state set at = at - 100000")
    db.close()
    began = time.monotonic()
    assert d.stale("notices") and [c.name for c in source.search_quick(profile(), 20)] == [c.name for c in found] and time.monotonic() - began < 2
    slow.set()
    for _ in range(100):
        if not d.stale("notices"):
            break
        time.sleep(0.05)
    assert d.stale("notices") == []


def test_the_last_version_of_a_notice_counts_and_archives_are_loaded_once(data):
    d, mock = data
    assert len(d.stale("notices")) == 3
    found = AwardSource(d, httpx.Client()).search(profile(), 20)
    calls = len(mock.calls)
    assert [c.name for c in found if c.name.startswith("Falk")] == ["Falk Elektro GmbH"] and calls == 3
    falk = next(c for c in found if c.name.startswith("Falk"))
    assert falk.raw["occasion"]["title"] == "Elektroarbeiten Grundschule" and falk.raw["occasion"]["value"] == 250000 and falk.city == "Kassel"
    assert falk.raw["_place"]["from"] == "Kassel" and falk.distance_km < 10
    AwardSource(d, httpx.Client()).search(profile(), 20)
    assert len(mock.calls) == calls and d.stale("notices") == []


def test_winners_are_companies_of_the_wanted_size_and_trade(data):
    source = AwardSource(data[0], httpx.Client())
    assert source.count(profile()) is None  # nothing on this computer yet, and counting must not download it
    names = {c.name for c in source.search(profile(), 20)}
    assert names == {"Falk Elektro GmbH", "Riesen Service AG", "Blitz Blank GmbH"}  # no joint bidders, nobody from Munich
    assert {c.name for c in source.search(profile(small_only=True), 20)} == {"Falk Elektro GmbH", "Blitz Blank GmbH"}
    assert [c.name for c in source.search(profile(industries=["Elektriker"]), 20)] == ["Falk Elektro GmbH"]
    assert source.count(profile()) == 3 and source.count(profile(industries=["Reinigung"], small_only=True)) == 1
    both = next(c for c in source.search(profile(), 20) if c.name.startswith("Blitz"))
    assert both.raw["occasion"]["value"] == 0  # two winners share 90,000 €: nobody knows who got how much


def test_open_calls_are_found_by_their_title_and_drop_out_after_the_deadline(data):
    d, mock = data
    xml = "<cac:TenderSubmissionDeadlinePeriod><cbc:EndDate>{}+01:00</cbc:EndDate></cac:TenderSubmissionDeadlinePeriod>"
    soon = (TODAY + timedelta(days=9)).isoformat()
    mock.get(NOTICE.format(id="c1")).mock(return_value=httpx.Response(200, text=xml.format(soon)))
    mock.get(NOTICE.format(id="c2")).mock(return_value=httpx.Response(200, text=xml.format(ago(1))))
    found = CallSource(d, httpx.Client()).search(profile(mode="inquiry", industries=["Maler"]), 20)
    assert [(c.name, c.raw["occasion"]["until"]) for c in found] == [("Landkreis Kassel", soon)]  # the general code hides nothing
    fit = check_fit(profile(mode="inquiry", industries=["Maler"], offer_summary="Wir sind ein Malerbetrieb."), found[0], "", None)
    assert fit.reason == "Aus der Bekanntmachung: „Anstrich von sechs Gruppenräumen in den Sommerferien“" and fit.value > 0.6


def test_hardly_any_tender_nearby_then_the_next_hundred_kilometres(tmp_path):
    from reachpilot.db import init_db
    from reachpilot.pipeline import run_campaign
    from tests.test_pipeline import make_services

    asked = []

    class Tenders:
        name = "ausschreibungen"

        def search(self, wanted, limit):
            asked.append(wanted.radius_km)
            occasion = {"kind": "call", "title": "Malerarbeiten", "day": ago(2), "link": "x", "strength": 0.5}
            far = Candidate(name="Stadt Beispiel", source="ausschreibungen", source_url="x", distance_km=70, raw={"occasion": occasion})
            return [far] if wanted.radius_km >= 70 else []

    services = make_services()
    services.sources = {"ausschreibungen": Tenders()}
    concept = "firms-company-ausschreibungen-finden--bau-und-handwerk"
    wanted = profile(mode="inquiry", industries=["Maler"], radius_km=50, sources=["calls"], concept=concept)
    with Session(init_db(f"sqlite:///{tmp_path}/x.db")) as s:
        camp = Campaign(mode="inquiry", concept=concept, description="Malerarbeiten Kassel", profile_json=wanted.model_dump_json(), status="running")
        s.add(camp)
        s.commit()
        run_campaign(s, camp.id, services)
        s.refresh(camp)
        assert asked == [50, 100] and "bis 100 km gesucht (1 weitere)" in camp.progress


def test_research_projects_customers_and_partners(data):
    source = ResearchSource(data[0], httpx.Client())
    found = source.search(profile(small_only=True), 20)
    assert [c.name for c in found][0] == "Nordhessen Speicher GmbH" and len(found) == 2  # leads a project that ends soon
    best = found[0].raw["occasion"]
    assert best["acronym"] == "HYDRO" and best["count"] == 2 and found[0].raw["street"] == "Musterweg 3"
    assert "Universitaet Kassel" in {c.name for c in source.search(profile(mode="inquiry"), 20)}
    assert {c.name for c in source.search(profile(mode="inquiry", industries=["Hochschule"]), 20)} == {"Universitaet Kassel"}
    assert source.search(profile(regions=["Hamburg"]), 20) == []


def test_a_topic_sorts_out_the_rest():
    def cand(title, strength=0.5):
        return Candidate(name=title, source="cordis", source_url=title, raw={"occasion": {"title": title, "strength": strength}, "about": title})

    found = sort_by_topic(["Hydrogen storage"], [cand("Hydrogen storage for small towns"), cand("Medieval music")], None)
    assert [c.name for c in found] == ["Hydrogen storage for small towns"] and found[0].match == "exact"


def test_unknown_town_is_asked_on_the_map(data):
    source = ResearchSource(data[0], httpx.Client(), locate=lambda name: (51.31, 9.48) if name == "Neustadt" else None)
    assert source.search(profile(regions=["Neustadt"]), 20)
    with pytest.raises(ValueError, match="Ort nicht gefunden"):
        source.search(profile(regions=["Nirgendwo"]), 20)


def test_deadline_and_documents():
    xml = (
        "<cac:ParticipationRequestReceptionPeriod><cbc:EndDate>2027-01-05+01:00</cbc:EndDate></cac:ParticipationRequestReceptionPeriod>"
        "<cac:CallForTendersDocumentReference><cac:Attachment><cbc:URI>https://a.example/x?a=1&amp;b=2</cbc:URI></cac:Attachment>"
        "</cac:CallForTendersDocumentReference>"
    )
    assert deadline_in(xml) == {"until": "2027-01-05", "documents": "https://a.example/x?a=1&b=2"} and deadline_in("<a/>") == {}


def test_names_and_towns_are_cleaned():
    assert nice_name("BLAUDELTA GMBH & CO. KG") == "Blaudelta GmbH & Co. KG" and nice_name("BlauDelta GmbH") == "BlauDelta GmbH"
    assert town("Musterweg 7, Bad Arolsen") == "Bad Arolsen" and town("Angern OT Bertingen") == "Angern"
    assert buyer_name("Land X, vertreten durch das Bezirksamt") == "Land X" and buyer_name("Stadt Kassel") == "Stadt Kassel"
    assert spot("80331", "MUNCHEN")[2] == "München" and spot("50667", "KOLN")[2] == "Köln"


def test_places_without_a_server():
    assert at_postcode("10625")[2] == "Berlin" and at_postcode("99999") is None
    assert at_town("Kassel") and at_town("Neustadt") is None  # there are many of them
    assert bearing(50, 8, 51, 8) == 0 and 110 < km_between(50, 8, 51, 8) < 112


# --- what kind of organisation -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["Stadtverwaltung Fulda", "Bundesamt für Strahlenschutz", "Studierendenwerk Kassel AöR", "Caritasverband e.V."])
def test_public_bodies(name):
    assert is_public_body(name) and is_excluded(TargetProfile(offer_summary="x", small_only=True), Candidate(name=name, source="t", source_url="u"))


def test_groups_and_small_companies():
    assert is_corporation("Siemens AG") and is_corporation("DB Cargo AG")
    assert not is_corporation("DBX Werkstatt GmbH") and not is_corporation("Sickermann GmbH") and not is_public_body("Stadtfalk GmbH")
    assert staff_in("Ein Team aus 12 Kollegen. Weltweit arbeiten 14.000 Mitarbeiter bei uns.")[0] == 14000
    assert staff_in("Seit 1998 Mitarbeiter im Blick.") == (0, "")


def test_too_many_staff_rule_a_match_out_with_the_proof():
    small = TargetProfile(mode="sales", offer_summary="Wir beraten.", small_only=True)
    fit = check_fit(small, Candidate(name="Groß GmbH", source="t", source_url="u"), "Wir sind 4.500 Mitarbeitende an 30 Orten.", None)
    assert fit.rejected and fit.criteria[0]["evidence"] == "Wir sind 4.500 Mitarbeitende an 30 Orten."


# --- the website of a company --------------------------------------------------------------------------------------------------------------


def test_names_become_likely_addresses():
    assert split_name("Nordlicht GmbH Unternehmenszentrale") == ("nordlicht", "gmbh")
    assert split_name("Müller & Sohn GmbH & Co. KG") == ("mueller & sohn", "gmbh & co kg")
    assert guesses("Flinke Kurbel GmbH")[:2] == ["flinkekurbel.de", "flinke-kurbel.de"] and "tilvo.de" in guesses("TILVO Berlin GmbH", "Berlin")
    assert "beispiel-gmbh.de" in guesses("Kunibert Beispiel GmbH") and guesses("musterversand.de AG")[0] == "musterversand.de"
    assert named_in("Mehr auf www.tilvo-group.com oder jobs@gmx.de", "TILVO Berlin GmbH") == ["tilvo-group.com"]
    assert like("qmw-buehnentechnik.de", "QMW Bühnentechnik GmbH") and not like("andere-seite.de", "Falk Elektro GmbH")


def fetcher_for(pages: dict[str, str]) -> Fetcher:
    def answer(request):
        html = pages.get(str(request.url))
        return httpx.Response(200, html=html) if html else httpx.Response(404)

    return Fetcher(httpx.Client(transport=httpx.MockTransport(answer)), "test", delay_s=0)


def test_a_guess_counts_only_if_the_site_proves_it():
    pages = {
        "https://www.flinke-kurbel.de/": "<p>Elektroumbau für Lastenräder</p><a href='/impressum'>Impressum</a>",
        "https://www.flinke-kurbel.de/impressum": "<p>Flinke Kurbel GmbH, 10557 Berlin</p>",
        "https://www.flinkekurbel.de/": "<p>Mühle Flinke Kurbel in Bayern</p>",
    }
    there = lambda host: f"https://www.{host}/" if f"https://www.{host}/" in pages else ""  # noqa: E731
    assert find_homepage("Flinke Kurbel GmbH", "Berlin", fetcher_for(pages), ask=there) == "https://www.flinke-kurbel.de/"
    assert find_homepage("Flinke Kurbel GmbH", "Hamburg", fetcher_for(pages), ask=there) == ""  # somebody else of the same name
    assert find_homepage("Flinke Kurbel GmbH", "Moabit", fetcher_for(pages), code="10557", ask=there)
    assert proves("Trattoria Sole, Musterweg 1, Kassel", "Trattoria Sole", "Kassel")
    assert not proves("Trattoria Sole Kassel", "Sole Mio GmbH", "Kassel")


def test_the_company_decides_how_it_is_spelled():
    assert spelled("Blaudelta GmbH", "Impressum\nBlauDelta GmbH\nBerlin") == "BlauDelta GmbH"
    assert spelled("Schafer Bau GmbH", "Schäfer Bau GmbH") == "Schäfer Bau GmbH" and spelled("Falk GmbH", "FALK GMBH") == "Falk GmbH"


def test_what_a_site_says_about_itself():
    assert about_line('<meta property="og:description" content="Wir bauen Messger&auml;te f&uuml;r Labore.">') == "Wir bauen Messgeräte für Labore."
    assert about_line('<meta name="description" content="Start">') == ""
    assert about_line('<meta name="description" content="Wert ersetzen durch die gemeinsame Beschreibung">') == ""
    signs = '<meta name="description" content="Ihr Partner für Netzwerke ▷ Beratung ✓ Planung, ✅ Einbau ✅ ">'
    assert about_line(signs) == "Ihr Partner für Netzwerke. Beratung, Planung, Einbau"
    text, _ = html_to_text("<html><head><title>Falk Elektro</title></head><body><div id='app'></div></body></html>", "https://x.example/")
    assert text == "Falk Elektro"  # the page itself is put together by scripts


# --- people ----------------------------------------------------------------------------------------------------------------------------------


def test_management_is_copied_from_the_imprint():
    assert decision_makers("Geschäftsführer: Dr. Max Muster, Erika Beispiel\nTelefon: 1") == [
        ("Dr. Max Muster", "Geschäftsführung"),
        ("Erika Beispiel", "Geschäftsführung"),
    ]
    assert decision_makers("Vertreten durch:\nKim Muster\nTomke Vorbild\nHandelsregister: HRB 1") == [
        ("Kim Muster", "laut Impressum"),
        ("Tomke Vorbild", "laut Impressum"),
    ]
    assert decision_makers("Vorstand: Mika Muster-Vorbild (Vorsitzende Person), Lou Beispiel\nAufsichtsrat")[0] == ("Mika Muster-Vorbild", "Vorstand")
    assert decision_makers("Geschäftsführung und Verwaltung\nTelefon 030 1\nAmtsgericht Berlin") == []


def test_nobody_is_called_frau_or_herr_by_guess():
    assert with_titles("Dipl.-Ing. Kim Neumann") == "Kim Neumann" and with_titles("Prof. Dr. Hanna Weiß") == "Dr. Hanna Weiß"
    assert hello("Prof. Dr. Hanna Weiß") == "Guten Tag Dr. Hanna Weiß," and hello("") == "Guten Tag,"


# --- a second search -------------------------------------------------------------------------------------------------------------------------


def won(title: str, day: str, name: str = "Falk Elektro GmbH", kind: str = "award", strength: float = 0.4) -> Candidate:
    occasion = {"kind": kind, "title": title, "day": day, "buyer": "Stadt Kassel", "value": 0, "link": "https://v.example/1", "strength": strength}
    link = f"https://v.example/{title}"
    return Candidate(name=name, city="Kassel", source="vergabe", source_url=link, match="exact", raw={"occasion": occasion, "about": title})


def searched(client, cands: list[Candidate], cid: int = 0) -> dict:
    services = client.app.state.services
    services.sources["vergabe"].cands = cands
    if not cid:
        profile = TargetProfile(mode="sales", offer_summary="Wir vermitteln Fachkräfte.", sources=["awards"], regions=["Kassel"])
        with Session(client.app.state.engine) as s:
            camp = Campaign(mode="sales", concept="firms-company-kunden-gewinnen", description="x", profile_json=profile.model_dump_json())
            s.add(camp)
            s.commit()
            cid = camp.id
    client.post(f"/api/campaigns/{cid}/run")
    return client.get(f"/api/campaigns/{cid}").json()


@pytest.fixture
def app(tmp_path, monkeypatch):
    from tests.test_pipeline import ListSource, make_services

    monkeypatch.setattr("reachpilot.pipeline.find_homepage", lambda *a, **k: "")
    services = make_services()
    services.sources["vergabe"], services.quick, services.sender_name = ListSource("vergabe", []), True, "Alex Demo"
    with TestClient(create_app(Settings(db_url=f"sqlite:///{tmp_path}/t.db", fetch_delay_s=0), services=services)) as client:
        yield client


def test_a_town_that_asks_twice_is_two_matches_and_a_company_is_one(app):
    calls = [won("Malerarbeiten Kita", ago(5), "Stadt Kassel", "call"), won("Malerarbeiten Schule", ago(4), "Stadt Kassel", "call")]
    found = searched(app, calls)
    assert len(found["organisations"]) == 2
    assert len(searched(app, calls, found["id"])["organisations"]) == 2  # and none of them twice
    assert len(searched(app, [won("Kita", ago(5)), won("Schule", ago(4))])["organisations"]) == 1
    app.post(f"/api/orgs/{found['organisations'][0]['id']}/block")
    assert searched(app, calls)["organisations"] == []  # whoever objected does not come back with the next call


def test_another_contract_brings_a_known_company_up_again(app):
    first = searched(app, [won("Neubau Kita", ago(30))])
    cid, (org,) = first["id"], first["organisations"]
    assert "Neubau Kita" in org["message"]["body"]
    app.put(f"/api/campaigns/{cid}/watch", json={"on": True})
    app.put(f"/api/orgs/{org['id']}/track", json={"state": "contacted"})
    again = searched(app, [won("Umbau Rathaus", ago(1), strength=0.9)], cid)
    assert "Bekannte Treffer mit neuem Anlass: 1" in again["progress"] and len(again["organisations"]) == 1
    now = again["organisations"][0]
    assert now["occasion"]["title"] == "Umbau Rathaus" and "Umbau Rathaus" in now["message"]["body"] and now["fit"]["value"] > org["fit"]["value"]
    today = app.get("/today").text
    assert "1 neuer Treffer" in today and "Glückwunsch zum Auftrag „Umbau Rathaus“. Am " in today  # the best day to ask again
    page = app.get(f"/orgs/{org['id']}?lang=en").text
    assert "New occasion: Public contract" in page
    # a text of the user's own stays, and so does a no
    app.patch(f"/api/messages/{now['message']['id']}", json={"body": "Mein eigener Text"})
    third = searched(app, [won("Dach Turnhalle", ago(0))], cid)["organisations"][0]
    assert third["message"]["body"] == "Mein eigener Text" and third["occasion"]["title"] == "Dach Turnhalle"
    app.put(f"/api/orgs/{org['id']}/track", json={"state": "lost"})
    with Session(app.app.state.engine) as s:
        o = s.get(Organisation, org["id"])
        o.raw_json = o.raw_json.replace(ago(0), ago(9))
        s.add(o)
        s.commit()
    assert searched(app, [won("Tore", ago(0))], cid)["organisations"][0]["occasion"]["title"] == "Dach Turnhalle"


# --- sentences ------------------------------------------------------------------------------------------------------------------------------

AWARD = {"kind": "award", "title": "Bundesministerium für Umwelt und Klimaschutz - Neubau - Lüftung - Vergabe 1827/2026"}
AWARD |= {"buyer": "Bund", "value": 3817515.0, "day": "2026-12-18", "count": 3, "since": "2026-10-01"}
RESEARCH = {"kind": "research", "title": "Hydrogen storage", "acronym": "HYDRO", "end": "2999-05-31", "role": "coordinator"}
CALL = {"kind": "call", "title": "Malerarbeiten Kita", "day": "2026-12-18", "until": "2027-01-14"}


def test_occasions_in_plain_words():
    assert short(AWARD["title"], 6) == "Neubau - Lüftung"  # the client in front and the file number at the end say little
    assert headline(CALL) == "Angebote bis 14. Januar 2027: „Malerarbeiten Kita“"
    assert "gewonnen haben" in opener(AWARD, True) and opener(RESEARCH, True).endswith("Deshalb schreiben wir Ihnen.")
    assert "habe ich gelesen" in opener(RESEARCH, False) and greeting(RESEARCH) == "Ihr Forschungsprojekt HYDRO finde ich spannend."


@pytest.mark.parametrize("occasion", [AWARD, RESEARCH, CALL, RESEARCH | {"end": "2020-01-31"}, {"kind": "call", "title": "x", "day": "2026-12-18"}])
def test_occasions_in_english(occasion):
    from reachpilot.occasions import lines

    what, _, more = lines(occasion)
    assert in_english(what) != what and (not more or in_english(more) != more)


def test_trade_and_topic_are_read_from_the_description():
    from reachpilot.concepts import BY_ID

    calls, staff = BY_ID["firms-company-ausschreibungen-finden"], BY_ID["firms-company-personal-und-weiterbildung-anbieten--fachkraefte-vermitteln"]
    assert trades_in("Wir sind ein Malerbetrieb in Kassel und möchten für Schulen arbeiten.", calls) == ["Maler"]
    assert trades_in("Wir vermitteln Elektriker in Hannover.", staff) == ["Elektriker"]
    assert topics_in("Wir entwickeln Batteriespeicher in Dresden und suchen Partner.") == ["Batteriespeicher"]
    assert topics_in("Firmen, die an Wasserstoff forschen") == ["Wasserstoff"]


def test_sources_are_attributed():
    """CC BY 4.0 asks for the names of the sources."""
    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    assert all(x in text for x in ("CORDIS", "GeoNames", "Bekanntmachungsservice", "CC0", "CC BY 4.0"))
