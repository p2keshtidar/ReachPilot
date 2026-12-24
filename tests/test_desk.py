"""After the search: reminders, history, calls, replies, blocking, letters, export and backup."""

import csv
import io
import re
import sqlite3
from datetime import date, timedelta

import httpx
import pytest
import respx
from docx import Document as Word
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.addresses import find_address, find_addresses, from_tags, lines
from reachpilot.app import create_app
from reachpilot.db import init_db
from reachpilot.desk import desk, workday
from reachpilot.geo import bearing
from reachpilot.letters import build
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Entry, Message, Organisation, Post, Score, Track
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.sources.osm import OSMSource
from reachpilot.views import radar
from tests.test_pipeline import make_services

TODAY = date.today()
SALES = "firms-company-kunden-gewinnen"


@pytest.fixture
def app(tmp_path):
    settings = Settings(db_url=f"sqlite:///{tmp_path}/t.db", fetch_delay_s=0, sender_name="Alex Demo")
    services = make_services()
    services.sender_name = "Alex Demo"
    with TestClient(create_app(settings, services=services)) as client:
        yield client


def seed(client, mode="sales", concept=SALES, n=1, status="ready"):
    """n organisations with a message, a phone number and an address."""
    ids = []
    with Session(client.app.state.engine) as s:
        camp = Campaign(
            mode=mode, concept=concept, description="Reservierungssystem für Restaurants", status=status, profile_json='{"offer_summary": "x"}'
        )
        s.add(camp)
        s.commit()
        for i in range(n):
            org = Organisation(
                campaign_id=camp.id,
                name=f"Trattoria {i}",
                city="Frankfurt",
                source="openstreetmap",
                source_url="https://www.openstreetmap.org/node/1",
                dedupe_key=f"sole{i}.example",
                name_key=f"trattoria-{i}|frankfurt",
                raw_json=f'{{"_place": {{"km": {i + 1}, "deg": {i * 90}, "from": "Frankfurt"}}}}',
            )
            s.add(org)
            s.commit()
            body = "Guten Tag,\n\nwir haben eine Idee für Sie.\n\nMit freundlichen Grüßen\nAlex Demo"
            s.add(Message(organisation_id=org.id, channel="letter", subject="Eine Idee", body=body, call_script="Guten Tag, hier ist Alex."))
            s.add(Contact(organisation_id=org.id, kind="phone", value="+49 (0) 69 12 34"))
            s.add(Contact(organisation_id=org.id, kind="address", value="Zeil 1, 60313 Frankfurt", source_url=org.source_url))
            s.add(Score(organisation_id=org.id, value=0.9 - i / 10))
            ids.append(org.id)
        s.commit()
        return camp.id, ids


def track(client, org_id):
    with Session(client.app.state.engine) as s:
        return s.exec(select(Track).where(Track.organisation_id == org_id)).first()


def test_a_contact_brings_a_reminder_and_shows_up_on_its_day(app):
    _, (org,) = seed(app)
    r = app.put(f"/api/orgs/{org}/track", json={"state": "contacted", "via": "letter"}).json()
    assert r == {"state": "contacted", "due": workday(TODAY + timedelta(days=7)).isoformat()}
    app.put(f"/api/orgs/{org}/track", json={"due": (TODAY + timedelta(days=3)).isoformat()})  # after a holiday the day above can lie further away
    assert "Trattoria 0" in app.get("/today").text.split("nächsten sieben Tagen")[1]
    app.put(f"/api/orgs/{org}/track", json={"due": TODAY.isoformat()})
    page = app.get("/today").text
    assert "Nachfassen und antworten (1)" in page and "Text zum Nachfassen" in page and "haben wir Ihnen geschrieben" in page
    assert 'class="count">1<' in app.get("/").text and "Heute steht eine Sache an." in app.get("/").text
    assert "Brief verschickt" in app.get(f"/orgs/{org}").text
    app.put(f"/api/orgs/{org}/track", json={"due": ""})
    assert "Heute wartet nichts auf dich" in app.get("/today").text


def test_yes_and_no_end_the_reminders(app):
    _, (org,) = seed(app)
    app.put(f"/api/orgs/{org}/track", json={"state": "answered"})
    assert track(app, org).due == workday(TODAY + timedelta(days=1)).isoformat()
    app.put(f"/api/orgs/{org}/track", json={"state": "won"})
    assert track(app, org).due == ""
    with Session(app.app.state.engine) as s:
        assert [e.text for e in s.exec(select(Entry).order_by(Entry.id))] == ["Antwort da", "Zusage"]


def test_planned_posts_appear_on_their_day(app):
    with Session(app.app.state.engine) as s:
        camp = Campaign(mode="audience", concept="offer", description="Café", status="ready")
        s.add(camp)
        s.commit()
        for days, status in ((0, "draft"), (3, "draft"), (0, "published"), (-30, "draft")):
            s.add(Post(campaign_id=camp.id, platform="Instagram", day=(TODAY + timedelta(days=days)).isoformat(), text=f"Text {days}", status=status))
        s.commit()
        d = desk(s)
        assert [p.text for p, _ in d.posts] == ["Text 0"] and [p.text for p, _ in d.later_posts] == ["Text 3"] and d.open == 1
    assert "Ist veröffentlicht" in app.get("/today").text


def test_calls_come_one_by_one(app):
    camp, (first, second) = seed(app, n=2)
    page = app.get(f"/campaigns/{camp}/calls").text
    assert "Trattoria 0" in page and 'href="tel:+496912 34"' not in page and 'href="tel:+49691234"' in page and "Noch 2 von 2" in page
    assert "konkreter Grund" in page  # the legal hint is part of the page
    r = app.post(f"/api/orgs/{first}/call", json={"outcome": "interested", "note": "will Preise"}).json()
    assert r["state"] == "answered" and r["due"] == workday(TODAY + timedelta(days=1)).isoformat()
    assert "Trattoria 1" in app.get(f"/campaigns/{camp}/calls").text
    app.post(f"/api/orgs/{second}/call", json={"outcome": "missed"})
    assert track(app, second).state == "open" and track(app, second).due == workday(TODAY + timedelta(days=1)).isoformat()
    assert "Alle angerufen" in app.get(f"/campaigns/{camp}/calls").text  # tried again tomorrow
    assert "will Preise" in app.get(f"/orgs/{first}").text


def test_a_reply_is_filed_and_read(app):
    _, (org,) = seed(app)
    r = app.post(f"/api/orgs/{org}/reply", json={"text": "Klingt gut, wir sind dabei! Rufen Sie uns an."}).json()
    assert r["kind"] == "interest" and r["state"] == "won" and "Wir freuen" not in r["answers"][0]["text"]
    assert track(app, org).state == "answered"  # the user decides about the yes
    assert "wir sind dabei" in app.get(f"/orgs/{org}").text
    ics = app.get(f"/api/orgs/{org}/appointment.ics", params={"at": "2027-01-14T15:00"}).text
    assert "DTSTART:20270114T150000" in ics and "Termin: Trattoria 0" in ics and "Zeil 1" in ics
    assert app.get(f"/api/orgs/{org}/appointment.ics", params={"at": "bald"}).status_code == 422
    assert app.post(f"/api/orgs/{org}/reply", json={"text": "  "}).status_code == 422


def test_whoever_objects_never_comes_up_again(app):
    camp, (org,) = seed(app)
    app.post(f"/api/orgs/{org}/block")
    with Session(app.app.state.engine) as s:
        assert s.exec(select(Message)).one().status == "blocked"
        search = Campaign(
            mode="sales", concept=SALES, description="noch mal", status="ready", profile_json='{"offer_summary": "x", "regions": ["Frankfurt"]}'
        )
        s.add(search)
        s.commit()
        again = search.id
    same = Candidate(name="Trattoria 0", city="Frankfurt", source="t", source_url="t#1")
    app.app.state.services.sources["openstreetmap"].cands = [same]
    app.post(f"/api/campaigns/{again}/run")
    assert app.get(f"/api/campaigns/{again}").json()["organisations"] == []
    page = app.get("/settings").text
    assert "Trattoria 0" in page
    assert app.delete(f"/api/blocked/{re.search(r'/api/blocked/([0-9]+)', page)[1]}").status_code == 200
    app.post(f"/api/campaigns/{again}/run")
    assert len(app.get(f"/api/campaigns/{again}").json()["organisations"]) == 1


def test_contacted_elsewhere_is_shown(app):
    _, (old,) = seed(app)
    camp, (new,) = seed(app)
    app.put(f"/api/orgs/{old}/track", json={"state": "contacted"})
    assert "Schon in einer anderen Suche" in app.get(f"/campaigns/{camp}").text and f'href="/orgs/{old}"' in app.get(f"/orgs/{new}").text


def test_letter_on_paper_and_as_word_file(app):
    camp, (org,) = seed(app)
    assert "Dein Absender fehlt noch" in app.get(f"/orgs/{org}/letter").text
    me = {"name": "Alex Demo", "street": "Hauptstraße 5", "postcode": "63065", "city": "Offenbach", "phone": "069 999"}
    assert app.put("/api/me", json=me).status_code == 200
    page = app.get(f"/orgs/{org}/letter").text
    assert "Absender fehlt" not in page and "Hauptstraße 5" in page and "60313 Frankfurt" in page and page.count("Mit freundlichen Grüßen") == 1
    assert "OpenStreetMap" in page and "keine weitere Post" in page  # source of the address and the right to object
    assert app.get(f"/campaigns/{camp}/letters").text.count('class="sheet"') == 1
    text = "\n".join(p.text for p in Word(io.BytesIO(app.get(f"/api/orgs/{org}/letter.docx").content)).paragraphs)
    assert "Hauptstraße 5" in text and "Zeil 1" in text and "wir haben eine Idee für Sie." in text and text.count("Mit freundlichen Grüßen") == 1


def test_missing_address_can_be_entered(app):
    _, (org,) = seed(app)
    with Session(app.app.state.engine) as s:
        s.delete(s.exec(select(Contact).where(Contact.kind == "address")).one())
        s.commit()
    assert "Adresse des Empfängers fehlt" in app.get(f"/orgs/{org}").text
    app.put(f"/api/orgs/{org}/address", json={"address": "Am Markt 3,  35390 Gießen"})
    assert "Am Markt 3, 35390 Gießen" in app.get(f"/orgs/{org}").text


def test_an_ordinary_request_needs_no_advertising_note():
    x = build(
        Me(name="Alex"), "Praxis", "Zeil 1, 60313 Frankfurt", "Anfrage", "Guten Tag,\n\nhaben Sie Platz?\n\nMit freundlichen Grüßen\nAlex", "inquiry"
    )
    assert x.note == "" and x.paragraphs == ["Guten Tag,", "haben Sie Platz?"] and x.to == ["Praxis", "Zeil 1", "60313 Frankfurt"]


@pytest.mark.parametrize(
    ("text", "address"),
    [
        ("Impressum Trattoria Sole GmbH Zeil 12 60313 Frankfurt am Main Telefon 069 123", "Zeil 12, 60313 Frankfurt am Main"),
        ("Musterfirma\nBerliner Straße 10-12\n63065 Offenbach\nTel", "Berliner Straße 10-12, 63065 Offenbach"),
        ("Kanzlei Dr. Weber, Am Alten Markt 3a, 53111 Bonn, Deutschland", "Am Alten Markt 3a, 53111 Bonn"),
        ("Max-Planck-Str. 5, D-65185 Wiesbaden Geschäftsführer: X", "Max-Planck-Str. 5, 65185 Wiesbaden"),
        ("Straße des 17. Juni 135, 10623 Berlin", "Straße des 17. Juni 135, 10623 Berlin"),
        ("Praxis Müller\nHauptstr.\n12\n35390 Gießen", "Hauptstr. 12, 35390 Gießen"),
        ("Tel. 069 12345 Frankfurt", ""),
        ("HRB 12345 Amtsgericht", ""),
        ("keine Adresse", ""),
    ],
)
def test_addresses_in_an_imprint(text, address):
    assert find_address(text) == address


def test_the_map_decides_between_several_addresses():
    text = "Autohaus Muster\nHauptstraße 1\n63450 Hanau\nWebdesign: Agentur X, Siemensstraße 10, 63263 Neu-Isenburg"
    assert find_addresses(text) == ["Hauptstraße 1, 63450 Hanau", "Siemensstraße 10, 63263 Neu-Isenburg"]
    agency_first = "Siemensstraße 10, 63263 Neu-Isenburg\nHauptstraße 1, 63450 Hanau"
    assert find_address(agency_first, on_map="Hauptstr. 1, 63450 Hanau") == "Hauptstraße 1, 63450 Hanau"
    assert find_address(agency_first, city="Hanau") == "Hauptstraße 1, 63450 Hanau"
    assert find_address("Siemensstraße 10, 63263 Neu-Isenburg", on_map="Hauptstr. 1, 63450 Hanau") == "Hauptstr. 1, 63450 Hanau"


@respx.mock
def test_position_on_the_map_becomes_an_address():
    where = {"road": "Zeil", "house_number": "1", "postcode": "60313", "city": "Frankfurt am Main"}
    route = respx.get("https://nominatim.openstreetmap.org/reverse").mock(return_value=httpx.Response(200, json={"address": where}))
    source = OSMSource(httpx.Client(), "t")
    source.gap_s = 0
    here = Candidate(name="x", source="openstreetmap", source_url="u", raw={"_place": {"km": 1, "deg": 0, "lat": 50.1, "lon": 8.6}})
    assert source.locate(here) == "Zeil 1, 60313 Frankfurt am Main"
    route.mock(return_value=httpx.Response(200, json={"address": {"road": "Zeil"}}))
    assert source.locate(here) == "" and source.locate(here.model_copy(update={"raw": {}})) == ""


def test_address_from_the_map():
    tags = {"addr:street": "Zeil", "addr:housenumber": "1", "addr:postcode": "60313", "addr:city": "Frankfurt"}
    assert from_tags(tags) == "Zeil 1, 60313 Frankfurt" and lines(from_tags(tags)) == ["Zeil 1", "60313 Frankfurt"]
    assert from_tags({"addr:street": "Zeil"}) == ""


def test_radar_shows_distance_and_direction():
    assert bearing(50, 8, 51, 8) == 0 and bearing(50, 8, 50, 9) == 90
    orgs = [{"id": i, "name": "x", "score": 0.7, "place": {"km": i, "deg": 90, "from": "Mainz"}} for i in (1, 2, 3)]
    r = radar(orgs)
    assert r["from"] == "Mainz" and [x["km"] for x in r["rings"]] == ["1", "2", "3"]
    assert {d["y"] for d in r["dots"]} == {160.0} and r["dots"][0]["x"] > r["dots"][-1]["x"] > 160  # further east, further right
    assert radar(orgs[:2]) is None


def test_results_page_compares_and_exports(app):
    camp, ids = seed(app, n=4)
    page = app.get(f"/campaigns/{camp}").text
    assert 'class="radar"' in page and "Alle Briefe drucken (4)" in page and "Nacheinander anrufen (4)" in page
    versus = app.get("/compare", params={"id": ids[:3]}).text
    assert "Trattoria 0" in versus and "Trattoria 2" in versus and "Trattoria 3" not in versus
    assert app.get("/compare", params={"id": ids[:1]}).status_code == 404
    with Session(app.app.state.engine) as s:
        org = s.get(Organisation, ids[0])
        org.name = "=HYPERLINK()"
        s.add(org)
        s.commit()
    rows = list(csv.DictReader(io.StringIO(app.get(f"/api/campaigns/{camp}/matches.csv").text.lstrip("﻿")), delimiter=";"))
    assert len(rows) == 4 and rows[0]["Name"] == "'=HYPERLINK()" and rows[0]["Telefon"] == "+49 (0) 69 12 34" and rows[0]["Stand"] == "offen"


def test_notice_prints_with_strips(app):
    app.put("/api/me", json={"name": "Alex Demo", "phone": "069 999"})
    with Session(app.app.state.engine) as s:
        camp = Campaign(mode="audience", concept="people-person-freunde-finden", description="Freunde", status="ready")
        s.add(camp)
        s.commit()
        post = Post(campaign_id=camp.id, platform="Aushang", day=TODAY.isoformat(), topic="Freunde", text="Wer hat Lust auf Kino?\nIch bin neu hier.")
        s.add(post)
        s.commit()
        cid, pid = camp.id, post.id
    page = app.get(f"/posts/{pid}/print").text
    assert page.count('class="strip"') == 9 and "Wer hat Lust auf Kino?</h1>" in page and "069 999" in page
    assert f"/posts/{pid}/print" in app.get(f"/campaigns/{cid}").text


def test_backup_is_a_complete_database(app, tmp_path):
    seed(app, n=2)
    file = tmp_path / "copy.db"
    file.write_bytes(app.get("/api/backup").content)
    with sqlite3.connect(file) as db:
        assert db.execute("select count(*) from organisation").fetchone() == (2,)


def test_deleting_a_search_deletes_its_history(app):
    camp, (org,) = seed(app)
    app.post(f"/api/orgs/{org}/notes", json={"text": "Frau Klein zurückrufen"})
    app.delete(f"/api/campaigns/{camp}")
    with Session(app.app.state.engine) as s:
        assert not s.exec(select(Entry)).all() and not s.exec(select(Contact)).all()


def test_status_of_the_language_model(app):
    assert app.get("/api/status").json()["ok"] is True  # tests use the fake model
    app.app.state.settings.llm, app.app.state.settings.ollama_url = "ollama", "http://127.0.0.1:9"
    r = app.get("/api/status").json()
    assert r["ok"] is False and "ollama serve" in r["help"]


def test_old_databases_get_the_new_columns(tmp_path):
    file = tmp_path / "old.db"
    with sqlite3.connect(file) as db:
        db.execute("create table track (id integer primary key, organisation_id integer, state varchar, note varchar, updated_at datetime)")
        db.execute("insert into track values (1, 1, 'contacted', '', '2026-01-01 00:00:00')")
    with Session(init_db(f"sqlite:///{file}")) as s:
        row = s.exec(select(Track)).one()
        assert row.state == "contacted" and row.due == ""


def test_pages_exist_in_english(app):
    camp, (org, _) = seed(app, n=2)
    for url, words in (
        ("/today", "Nothing is waiting"),
        (f"/campaigns/{camp}/calls", "What you can say"),
        (f"/orgs/{org}", "Got an answer?"),
        ("/settings", "About you"),
    ):
        assert words in app.get(url, params={"lang": "en"}).text


def test_the_list_of_searches_shows_how_far_you_are(app):
    _, (first, *_) = seed(app, n=3)
    app.put(f"/api/orgs/{first}/track", json={"state": "contacted"})
    page = app.get("/").text
    assert "3 Treffer" in page and "1 kontaktiert" in page


def test_the_week_and_what_was_done_today(app):
    camp, ids = seed(app, n=4)
    app.put(f"/api/orgs/{ids[0]}/track", json={"due": TODAY.isoformat()})
    for i in ids[1:3]:
        app.put(f"/api/orgs/{i}/track", json={"due": (TODAY + timedelta(days=2)).isoformat()})
    page = app.get("/today").text
    day = (TODAY + timedelta(days=2)).isoformat()
    assert f'href="#day-{day}"' in page and f'id="day-{day}"' in page and page.count('class="week-strip"') == 1
    assert "hast du dich heute schon gekümmert" not in page and 'data-lit="0.0"' in page  # a reminder alone is no contact
    app.post(f"/api/orgs/{ids[3]}/call", json={"outcome": "interested"})
    page = app.get("/today").text
    assert "Um einen Kontakt hast du dich heute schon gekümmert." in page and "1 erledigt, 1 offen" in page and 'data-lit="0.5"' in page
    with Session(app.app.state.engine) as s:
        week = desk(s).week(TODAY)  # whoever is interested hears from the user tomorrow
        assert len(week) == 7 and sum(w["many"] for w in week) == 3 and week[1]["many"] >= 2 and desk(s, TODAY + timedelta(days=1)).done == 0


def test_the_stream_from_contact_to_yes(app):
    _, ids = seed(app, n=4)
    for i in ids:
        app.put(f"/api/orgs/{i}/track", json={"state": "contacted", "via": "letter"})
    app.put(f"/api/orgs/{ids[0]}/track", json={"state": "answered"})
    app.put(f"/api/orgs/{ids[0]}/track", json={"state": "won"})
    page = app.get("/numbers").text
    assert "Kontaktiert: 4, Haben geantwortet: 1, Zusagen: 1" in page and "3 haben noch nicht geantwortet." in page


def test_nobody_is_reminded_on_a_holiday():
    assert workday(date(2026, 12, 25)) == date(2026, 12, 28) and workday(date(2027, 3, 26)) == date(2027, 3, 30)  # over Easter
    assert workday(date(2026, 12, 28)) == date(2026, 12, 28)
