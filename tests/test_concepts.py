"""Every concept must work from the first click to a result, and the app must keep strangers out."""

import json
import re
import sqlite3
import threading
import time
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.fit import FitCheck, _digest
from reachpilot.app import create_app
from reachpilot.choices import questions_of
from reachpilot.concepts import ALL, BY_ID, DEFAULT, TREE, WHO, get, load_tree, usual_places
from reachpilot.db import init_db
from reachpilot.i18n import translator
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Contact, Organisation
from reachpilot.profile import TargetProfile, draft_profile, missing_fields
from reachpilot.security import is_public
from reachpilot.settings import Settings
from reachpilot.social import FORMATS, PLATFORMS, Brief, facts_for, missing, slots, suitable
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import INDUSTRY_NAMES
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import Letter, write_message
from tests.test_pipeline import ListSource, make_services

GOALS = [c.id for c in TREE if not c.micro[0]]


def test_tree_is_complete():
    assert len({c.id for c in TREE}) == len(TREE) >= 250 and set(DEFAULT.values()) <= set(BY_ID)
    for door in ("firms", "people"):
        for who in WHO:
            assert len({c.area for c in TREE if c.door == door and c.who == who}) >= 3
    for c in TREE:
        assert set(c.industries) <= set(INDUSTRY_NAMES) and set(c.kinds) <= set(FORMATS) and set(c.platforms) <= set(PLATFORMS), c.id
        assert c.example and all(c.area) and all(c.title) and BY_ID[c.plan] in ALL, c.id
        assert c.mode != "audience" and c.questions and (c.plan == "job" or (c.ask and c.call)), c.id  # nothing is published any more


def test_micro_goals_inherit_and_sharpen():
    c = BY_ID["firms-person-anwalt-finden--mietrecht"]
    assert c.plan == "advisor" and c.industries == ["Anwalt"] and c.must == ["Mietrecht"] and "Rechtsanwalt" in c.words
    p = draft_profile("Ich brauche Hilfe in Bonn", "inquiry", FakeLLM(), c.id)
    assert p.must_have == ["Mietrecht"] and p.industries == ["Anwalt"]
    assert "Fachanwalt" in p.nice_to_have and "Fachanwalt" in BY_ID["firms-company-anwalt-finden--markenrecht"].nice
    assert "Gericht" in draft_profile("Leute in Leipzig", "inquiry", FakeLLM(), "people-person-gruppen-und-orte-finden--offene-treffs").exclusions
    assert draft_profile("Ich suche in Mainz", "job_application", FakeLLM(), "firms-person-stelle-finden--minijob").employment_type == "Minijob"


def test_mistake_in_the_catalog_names_the_line():
    with pytest.raises(ValueError, match="Zeile 3"):
        load_tree("@ firms, person\n= A | A\n- Ziel | Goal > gibtesnicht")


@pytest.mark.parametrize("concept", GOALS)
def test_every_goal_leads_to_a_result(tmp_path, concept):
    c = BY_ID[concept]
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as client:
        page = client.post("/campaigns", data={"concept": concept, "description": c.example})
        exact = client.get(str(page.url).replace("/campaigns", "/api/campaigns")).json()["concept"]  # the example may name a sub-goal
        assert c.title[0] in page.text and c.area[0].split(",")[0] in page.text and all(q.text in page.text for q in questions_of(exact))
        assert not c.tip[0] or c.tip[0][:30] in page.text
        form = {"offer_summary": c.example, "job_titles": "Python", "industries": "Restaurant", "regions": "Frankfurt am Main"}
        result = client.post(f"{page.url}/start", data=form).text
    assert 'class="rank"' in result and "data-post=" not in result
    assert 'id="doors"' in result and (c.door == "firms" or 'id="doors" open' in result)


def test_start_page_holds_the_whole_tree(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        page = client.get("/").text
        data = json.loads(re.search(r'id="tree">(.*?)</script>', page, re.S).group(1))
        assert len(data["entries"]) == len(TREE) and page.count("<option value=") == len(TREE)
        assert "Find a lawyer" in client.get("/?lang=en").text


def test_personal_notices_come_with_personal_places():
    assert list(suitable("people-person-freunde-finden"))[:2] == ["Aushang", "Kleinanzeige"]
    assert "Profiltext" not in suitable("people-company-angebot-bekannt-machen")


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


def test_other_computers_get_no_answer(settings, tmp_path):
    """With --host 0.0.0.0 a forged "Host: localhost" used to be enough to download the whole database."""
    app = create_app(settings, services=make_services())
    for address, status in (("192.168.1.20", 403), ("172.18.0.1", 403), ("fe80::1", 403), ("127.0.0.1", 200), ("::1", 200)):
        with TestClient(app, client=(address, 5000)) as client:
            assert client.get("/", headers={"host": "localhost"}).status_code == status, address
            assert status == 200 or client.get("/api/backup", headers={"host": "localhost"}).status_code == 403
    open_ = Settings(_env_file=None, db_url="sqlite://", data_dir=str(tmp_path), allow_network=True, accounts=True)
    with TestClient(create_app(open_, services=make_services()), client=("172.18.0.1", 5000)) as client:
        assert client.get("/login", headers={"host": "localhost"}).status_code == 200  # behind Docker
        assert client.get("/", headers={"host": "localhost"}).status_code == 401
        assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    with pytest.raises(RuntimeError):  # without accounts everybody could read everything
        create_app(open_.model_copy(update={"accounts": False}), services=make_services())
    compose = (Path(__file__).parents[1] / "docker-compose.yml").read_text(encoding="utf-8")
    assert all(p.startswith("127.0.0.1:") for p in re.findall(r'ports: \["([^"]+)"', compose)) and compose.count("ports:") == 2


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
        for column in ("concept", "watch", "last_run", "seen", "delivered", "sender_id", "project_id"):
            c.execute(f"ALTER TABLE campaign DROP COLUMN {column}")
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


def test_every_question_exists_in_english():
    t = translator("en")
    asked = {q for c in ALL for q in c.questions}
    assert all(t(q) != q for q in asked) and all(translator("de")(q) == q for q in asked)


def test_a_goal_without_sub_goal_knows_its_places_when_they_are_few():
    assert usual_places("firms-person-friseur-oder-kosmetik-finden") == ["Friseur", "Kosmetikstudio"]
    assert usual_places("firms-person-handwerker-finden") == []  # guessing one of twelve trades would be worse than asking


def test_advice_belongs_to_the_goal():
    """The base plan for doctors must not send the owner of a dog to the medical service."""
    assert "116117" in BY_ID["firms-person-praxis-finden"].tip[0] and "Tierklinik" in BY_ID["firms-person-tier-versorgen--tierpension"].tip[0]
    assert "Tierklinik" in BY_ID["firms-person-praxis-finden--tierarzt"].tip[0]  # nor should the search for a vet
    assert "0800 1110111" in BY_ID["firms-person-beratungsstelle-finden--sucht"].tip[1] and BY_ID["firms-person-sportangebot-finden"].tip == ("", "")
