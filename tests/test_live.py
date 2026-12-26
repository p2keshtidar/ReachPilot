import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.app import create_app
from reachpilot.instant import demands, instant_profile, places_in
from reachpilot.live import Board, Boards
from reachpilot.models import Campaign
from reachpilot.quick import neighbours
from reachpilot.sources.base import Candidate
from tests.test_pipeline import ListSource, make_services

WEDDING = "Ich suche in Freiburg ein Restaurant für unsere Hochzeit mit 60 Gästen, mit Terrasse und veganem Essen."
PARTY = "firms-person-ort-fuer-eine-feier--hochzeit"


def place(name, km=2.0, deg=90):
    raw = {"_place": {"km": km, "deg": deg}}
    return Candidate(name=name, city="Freiburg", source="openstreetmap", source_url=f"o/{name}", distance_km=km, match="exact", raw=raw)


def test_the_form_is_filled_without_a_language_model():
    p = instant_profile(WEDDING, "inquiry", PARTY)
    assert p.regions == ["Freiburg"] and p.industries == ["Restaurant"]
    assert p.must_have[:3] == ["Terrasse", "veganes Essen", "Platz für 60 Personen"]
    job = "Ich bin Buchhalterin und suche eine Teilzeitstelle in der Finanzbuchhaltung in Köln. DATEV ist Pflicht, keine Zeitarbeit."
    p = instant_profile(job, "job_application", "firms-person-stelle-finden")
    assert (p.job_titles, p.regions, p.must_have) == (["Buchhalterin", "Finanzbuchhaltung"], ["Köln"], ["DATEV"])
    assert (p.exclusions, p.employment_type) == (["Zeitarbeit"], "Teilzeit")


@pytest.mark.parametrize("text", ["Unser Wasserhahn tropft", "Ich suche ein Restaurant für unsere Hochzeit", "Wir suchen in Teilzeit Hilfe"])
def test_without_a_place_the_form_comes_at_once_and_asks(text):
    assert instant_profile(text, "inquiry", PARTY).regions == []


def test_a_town_in_small_letters_is_a_town():
    known = lambda name: name == "Köln"  # noqa: E731
    assert instant_profile("restaurant in ruhiger lage in köln", "inquiry", PARTY, known).regions == ["Köln"]


def test_own_words_are_read_right():
    p = instant_profile("Ich suche einen Ausbildungsplatz als Tischler in Kassel", "job_application", "firms-person-stelle-finden")
    assert p.job_titles == ["Tischler"] and p.employment_type == "Ausbildung"
    assert "Bank" in instant_profile("Unser Sportverein braucht Sponsoren", "inquiry", "firms-group-sponsoren-finden").industries


def test_studios_are_studios():
    text = "Ich bin Yogalehrerin in Mannheim und suche Studios, die mich buchen"
    assert instant_profile(text, "sales", "firms-person-erste-kunden-finden").industries == ["Fitnessstudio"]


def test_a_subject_is_no_town_and_a_request_ends_with_a_full_stop():
    from reachpilot.writer import for_recipient

    lessons = instant_profile("Nachhilfe in Mathe für meinen Sohn in Lübeck", "inquiry", "firms-person-kurs-oder-schule-finden--nachhilfe")
    assert lessons.regions == ["Lübeck"]
    assert for_recipient("Wir suchen einen Raum", "inquiry") == "Wir suchen einen Raum." and for_recipient("Geht das?", "inquiry") == "Geht das?"


def test_few_jobs_bring_neighbouring_titles():
    assert "Datenanalyse" in neighbours(["Data Science"]) and "Data Science" not in neighbours(["Data Science"])
    assert neighbours(["Leuchtturmwärter"]) == []


def test_only_real_towns_count():
    assert instant_profile("Ein Restaurant in Mitte für unsere Hochzeit", "inquiry", PARTY, is_town=lambda name: False) is None
    assert places_in("Ich suche in Teilzeit eine Stelle in Bad Homburg") == ["Bad Homburg"]
    assert demands("Ein Hotel mit Seminarraum und großem Garten für 30 Personen") == ["Seminarraum", "Garten"]


def test_the_board_knows_what_the_search_does():
    board = Boards().start(1)
    board.found([place("Adler"), place("Krone")], "Freiburg", 25)
    first = board.view()
    assert [d["state"] for d in first["dots"]] == ["found", "found"] and first["true_direction"]
    board.mark(place("Adler"), "fits", org=5, score=0.8)
    board.mark(place("Nobody"), "fits")  # unknown: nothing happens
    assert board.view()["dots"][0] | {"k": 0} == {"k": 0, "state": "fits", "km": 2.0, "deg": 90, "name": "Adler", "org": 5, "score": 0.8}
    assert board.view()["version"] == first["version"] + 1


def test_job_postings_have_a_distance_but_no_direction():
    board = Board(1)
    board.found([Candidate(name="A", city="Köln", source="arbeitsagentur", source_url="1", distance_km=3)], "Köln", 25)
    view = board.view()
    assert view["dots"][0]["km"] == 3 and not view["true_direction"]


def test_from_description_to_live_results(settings):
    services = make_services()
    services.quick = True
    services.sources = {"openstreetmap": ListSource("openstreetmap", [place(n, k, d) for n, k, d in (("Adler", 1, 10), ("Krone", 9, 200))])}
    with TestClient(create_app(settings, services=services)) as client:
        page = client.post("/campaigns", data={"concept": PARTY, "description": WEDDING})
        assert 'value="Freiburg"' in page.text and services.llm.calls == []  # the form is there with the very next page
        cid = int(page.url.path.rsplit("/", 1)[1])
        with Session(client.app.state.engine) as s:
            camp = s.exec(select(Campaign)).one()
            camp.status = "running"
            s.add(camp)
            s.commit()
        assert "data-live" in client.get(f"/campaigns/{cid}").text and "live.js" in client.get(f"/campaigns/{cid}").text
        with Session(client.app.state.engine) as s:
            camp = s.exec(select(Campaign)).one()
            camp.status = "intake"
            s.add(camp)
            s.commit()
        client.post(f"/campaigns/{cid}/start", data={"offer_summary": WEDDING, "industries": "Restaurant", "regions": "Freiburg", "radius_km": "25"})
        live = client.get(f"/api/campaigns/{cid}/live").json()
        assert live["status"] == "ready" and {d["name"]: d["state"] for d in live["dots"]} == {"Adler": "fits", "Krone": "fits"}
        assert "dots" not in client.get(f"/api/campaigns/{cid}/live?since={live['version']}").json()
        assert client.get("/api/campaigns/999/live").status_code == 404


def test_the_sentence_makes_a_goal_more_precise():
    from reachpilot.intent import micro_goal

    assert micro_goal("wer repariert mein Fahrrad in Freiburg", "firms-person-auto-oder-fahrrad-reparieren").endswith("--fahrrad")
    assert micro_goal("Ich brauche einen Kitaplatz in Leipzig", "firms-person-betreuung-finden").endswith("--kita-platz")
    assert micro_goal("Mein Auto oder mein Fahrrad", "firms-person-auto-oder-fahrrad-reparieren") == "firms-person-auto-oder-fahrrad-reparieren"
    assert micro_goal("egal", "firms-person-betreuung-finden--kita-platz").endswith("--kita-platz")


def test_nobody_waits_a_minute_for_the_map(monkeypatch):
    import threading

    from reachpilot.profile import TargetProfile
    from reachpilot.sources.osm import OSMSource

    source, never = OSMSource.__new__(OSMSource), threading.Event()
    monkeypatch.setattr(source, "search", lambda profile, limit: never.wait(30), raising=False)
    monkeypatch.setattr(source, "_selection", lambda region, profile, rules: [place("Radhaus")], raising=False)
    found = source.search_quick(TargetProfile(offer_summary="x", regions=["Freiburg"]), 10, patience=0.01)
    never.set()
    assert [c.name for c in found] == ["Radhaus"]


def test_the_quick_map_can_ask_for_every_trade():
    from reachpilot.sources.kinds import INDUSTRY_NAMES, NAMED, of_kind, osm_filters, single_tags

    assert single_tags(osm_filters(["Dachdecker"], [])) == [("craft", "roofer"), ("craft", "tinsmith")]
    left = [n for n in INDUSTRY_NAMES if not (single_tags(osm_filters([n], [])) or of_kind([n], NAMED))]
    assert all('"name"' in f or f.count('["') > 1 for n in left for f in osm_filters([n], []))  # known by their name alone, or two marks at once
