"""Every concept must work from the first click to a result, and the app must keep strangers out."""

import sqlite3
import threading
import time
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.fit import FitCheck, _digest
from reachpilot.app import create_app
from reachpilot.concepts import ALL, BY_ID, DEFAULT, get
from reachpilot.db import init_db
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Contact, Organisation
from reachpilot.profile import TargetProfile, missing_fields
from reachpilot.security import is_public
from reachpilot.settings import Settings
from reachpilot.social import FORMATS, Brief, facts_for, missing, slots
from reachpilot.sources.base import Candidate
from reachpilot.sources.osm import INDUSTRY_NAMES
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import Letter, write_message
from tests.test_pipeline import ListSource, make_services

SOON = (date.today() + timedelta(days=30)).isoformat()


def test_concepts_are_complete():
    assert len({c.id for c in ALL}) == len(ALL) and set(DEFAULT.values()) <= set(BY_ID)
    for c in ALL:
        assert set(c.industries) <= set(INDUSTRY_NAMES) and set(c.kinds) <= set(FORMATS)
        assert c.kinds if c.mode == "audience" else c.questions, c.id
        assert c.mode in ("audience", "job_application") and not c.from_map or (c.ask and c.call), c.id


@pytest.mark.parametrize("concept", [c.id for c in ALL])
def test_every_concept_leads_to_a_result(tmp_path, concept):
    c = BY_ID[concept]
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as client:
        start = client.get("/").text
        assert c.title[0] in start and f'value="{concept}"' in start
        page = client.post("/campaigns", data={"concept": concept, "description": c.example})
        assert c.title[0] in page.text and all(q in page.text for q in c.questions)
        form = {"offer_summary": c.example, "job_titles": "Python", "industries": "Restaurant", "regions": "Frankfurt am Main"}
        if c.mode == "audience":
            form = {
                "goal": c.example,
                "subject": "Kurse",
                "audience": "Leute",
                "platforms": "Facebook",
                "facts": "Es gibt drei neue Räume.",
                "event_date": SOON,
            }
        result = client.post(f"{page.url}/start", data=form).text
    assert ("data-post=" if c.mode == "audience" else 'class="rank"') in result


def test_each_concept_asks_its_own_question():
    said = set()
    for c in ALL:
        if not c.ask:
            continue
        p = TargetProfile(mode=c.mode, concept=c.id, offer_summary="Wir suchen Hilfe für unser Projekt.")
        llm = FakeLLM({Letter: lambda u: Letter(subject="x", body="Wir haben im letzten Jahr viel gebaut und machen weiter damit.")})
        d = write_message(p, Candidate(name="A", source="openstreetmap", source_url="u"), None, [], llm, "Alex")
        assert c.ask in d.body and c.call in d.call_script
        said.add(c.ask)
    assert len(said) == len([c for c in ALL if c.ask])


def test_initiative_application_needs_places_not_titles():
    p = TargetProfile(mode="job_application", concept="initiative", offer_summary="x", employment_type="Teilzeit")
    assert missing_fields(p) == ["industries", "regions"] and p.criteria() == []


def test_event_counts_down_and_names_the_date():
    b = Brief(goal="Konzert", audience="x", platforms=["X"], concept="event", event_date="2027-03-20")
    days = [d for d, _ in slots(b, date(2027, 3, 1))]
    assert days == [date(2027, 3, 6), date(2027, 3, 13), date(2027, 3, 17), date(2027, 3, 19)]
    assert "Samstag, 20. März 2027 (20.03.2027)" in facts_for(b, "")
    assert missing(b.model_copy(update={"event_date": ""})) == ["event_date"] == missing(b.model_copy(update={"event_date": "2020-01-01"}))


def test_other_websites_cannot_use_the_app(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        body = {"mode": "sales", "description": "x"}
        assert client.post("/api/campaigns", json=body, headers={"origin": "https://evil.example"}).status_code == 403
        assert client.post("/api/campaigns", json=body, headers={"sec-fetch-site": "cross-site"}).status_code == 403
        assert client.post("/api/campaigns", json=body, headers={"origin": "http://testserver"}).status_code == 201
        assert client.get("/", headers={"host": "evil.example"}).status_code == 400
        page = client.get("/")
        assert "script-src" not in page.text and "default-src 'self'" in page.headers["content-security-policy"]
        assert "<script>" not in page.text and "https://fonts" not in page.text


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1/", "http://192.168.1.1/admin", "http://10.0.0.5", "http://[::1]/", "http://169.254.169.254/latest"]
)
def test_crawler_stays_out_of_the_own_network(url):
    assert not is_public(url)
    called = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: called.append(r) or httpx.Response(200, html="geheim")))
    page = Fetcher(client, "t", delay_s=0, check_address=True).get(url)
    assert not page.ok and not called


def test_redirect_into_the_own_network_is_stopped():
    def site(request):
        assert request.url.host == "93.184.215.14"
        return httpx.Response(404) if request.url.path == "/robots.txt" else httpx.Response(302, headers={"location": "http://192.168.1.1/"})

    page = Fetcher(httpx.Client(transport=httpx.MockTransport(site)), "t", delay_s=0, check_address=True).get("http://93.184.215.14/")
    assert not page.ok


def test_sites_are_read_side_by_side_but_one_site_never_twice_at_once(settings):
    active, most, per_host = 0, 0, {}
    lock = threading.Lock()

    def site(request):
        nonlocal active, most
        host = request.url.host
        with lock:
            active += 1
            per_host[host] = per_host.get(host, 0) + 1
            most = max(most, active)
            assert per_host[host] == 1
        time.sleep(0.03)
        with lock:
            active -= 1
            per_host[host] -= 1
        return httpx.Response(200, html="<p>Ein Restaurant mit vielen Gästen.</p><a href='/kontakt'>Kontakt</a>")

    services = make_services()
    services.fetcher = Fetcher(httpx.Client(transport=httpx.MockTransport(site)), "t", delay_s=0)
    cands = [Candidate(name=f"R{i}", website=f"https://r{i}.example", source="openstreetmap", source_url=f"u{i}") for i in range(6)]
    services.sources = {"openstreetmap": ListSource("openstreetmap", cands)}
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        assert len(client.get(f"/api/campaigns/{cid}").json()["organisations"]) == 6
    assert most >= 3


def test_long_pages_are_shortened_to_what_matters():
    text = _digest("Anfang.\n" + "Füllzeile ohne Wert.\n" * 900 + "Unser Saal hat Platz für Hochzeiten.", ["Hochzeiten"])
    assert len(text) < 5200 and "Anfang." in text and "Hochzeiten" in text


def test_progress_and_complete_deletion(settings):
    app = create_app(settings, services=make_services())
    with TestClient(app) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        org = client.get(f"/api/campaigns/{cid}").json()["organisations"][0]
        assert org["track"] == "open" and client.put(f"/api/orgs/{org['id']}/track", json={"state": "answered"}).status_code == 200
        assert 'data-state="answered"' in client.get(f"/campaigns/{cid}").text
        assert client.delete(f"/api/campaigns/{cid}").status_code == 200
        assert client.get(f"/campaigns/{cid}").status_code == 404
        with Session(app.state.engine) as s:
            assert not s.exec(select(Organisation)).all() and not s.exec(select(Contact)).all()


def test_database_of_an_earlier_version_still_opens(tmp_path):
    path = tmp_path / "old.db"
    init_db(f"sqlite:///{path}").dispose()
    with sqlite3.connect(path) as c:
        c.execute("ALTER TABLE campaign DROP COLUMN concept")
        c.execute(
            "INSERT INTO campaign (created_at, mode, description, profile_json, status, progress, batch_approved, csv_text) "
            "VALUES ('2026-12-01 10:00:00', 'sales', 'alt', '', 'ready', '', 0, '')"
        )
    with Session(init_db(f"sqlite:///{path}")) as s:
        old = s.exec(select(Campaign)).one()
        assert old.description == "alt" and get(old.concept, old.mode).id == "customers"


def test_failed_criterion_costs_no_model_call():
    from reachpilot.agent.fit import check_fit

    llm = FakeLLM({FitCheck: lambda u: FitCheck(match="exact", reason="r")})
    p = TargetProfile(mode="inquiry", offer_summary="Feier", must_have=["Platz für mindestens 40 Personen"])
    fit = check_fit(p, Candidate(name="A", source="s", source_url="u"), "Wir haben 20 Plätze.", llm)
    assert fit.rejected and llm.calls == []


def test_deleting_a_document_removes_the_file(tmp_path):
    s = Settings(_env_file=None, db_url="sqlite://", data_dir=str(tmp_path / "user"))
    with TestClient(create_app(s, services=make_services())) as client:
        doc = client.post("/api/documents", files={"file": ("cv.txt", b"Lebenslauf mit Python")}).json()
        assert (tmp_path / "user/cv.txt").exists()
        client.delete(f"/api/documents/{doc['id']}")
        assert not (tmp_path / "user/cv.txt").exists()
