"""Regression tests for the findings of the final review."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.app import create_app
from reachpilot.db import init_db
from reachpilot.dedupe import merge_candidates
from reachpilot.llm.base import BaseJSONProvider, LLMError
from reachpilot.llm.fake import FakeLLM
from reachpilot.models import Campaign, Contact, Message, Organisation, Score
from reachpilot.pipeline import _contacts_for, run_campaign, send_campaign
from reachpilot.profile import TargetProfile
from reachpilot.rag import add_document
from reachpilot.sources.base import Candidate
from reachpilot.writer import Draft, Letter, write_message
from tests.test_pipeline import FakeSMTP, make_services, mock_web


def cand(**kw):
    base = {"name": "X", "city": "Frankfurt", "source": "t", "source_url": "u"}
    base.update(kw)
    return Candidate(**base)


# 1 – provider errors must not leave a campaign stuck in "running"
class HTTPFailing(BaseJSONProvider):
    def _raw(self, system, user, json_schema):
        raise httpx.ConnectError("ollama down")


def test_provider_transport_error_becomes_llm_error():
    from pydantic import BaseModel

    class M(BaseModel):
        a: int

    with pytest.raises(LLMError):
        HTTPFailing().complete("s", "u", M)


def _run(engine, services, mode="job_application"):
    with Session(engine) as s:
        camp = Campaign(mode=mode, description="Werkstudent Python")
        s.add(camp)
        s.commit()
        s.refresh(camp)
        run_campaign(s, camp.id, services)
        return s.get(Campaign, camp.id)


@respx.mock
def test_unexpected_writer_error_fails_only_that_message(engine):
    mock_web()
    services = make_services()

    def boom(user):
        raise RuntimeError("529 overloaded")

    services.llm.builders[Letter] = boom
    with Session(engine) as s:
        add_document(s, "cv.md", "Ich habe mit Python gearbeitet.", services.embedder)
        s.commit()
    camp = _run(engine, services)
    assert camp.status == "ready"
    with Session(engine) as s:
        msgs = s.exec(select(Message)).all()
        assert msgs and all(m.status == "failed" and "529" in m.block_reason for m in msgs)


def test_profile_error_marks_campaign_failed(engine):
    services = make_services()
    services.llm.builders[TargetProfile] = lambda u: (_ for _ in ()).throw(RuntimeError("401 invalid key"))
    camp = _run(engine, services)
    assert camp.status == "failed" and "401" in camp.progress


def test_stale_running_reset_on_startup(tmp_path):
    url = f"sqlite:///{tmp_path}/x.db"
    engine = init_db(url)
    with Session(engine) as s:
        s.add(Campaign(mode="sales", description="d", status="running"))
        s.commit()
    from reachpilot.settings import Settings

    with TestClient(create_app(Settings(db_url=url), services=make_services())) as client:
        assert client.get("/api/campaigns/1").json()["status"] == "failed"


# 2 – SQLite: WAL + busy timeout, each send committed immediately
def test_file_db_uses_wal(tmp_path):
    engine = init_db(f"sqlite:///{tmp_path}/w.db")
    with engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert c.exec_driver_sql("PRAGMA busy_timeout").scalar() >= 5000


@respx.mock
def test_each_send_is_committed_before_the_next(tmp_path):
    mock_web()
    engine = init_db(f"sqlite:///{tmp_path}/s.db")
    services = make_services()
    camp = _run(engine, services)
    seen = []

    class Watching:
        def send(self, to, subject, body, attachments=None):
            with Session(engine) as other:
                seen.append(len(other.exec(select(Message).where(Message.status == "sent")).all()))

    services.email_channel = Watching()
    with Session(engine) as s:
        c = s.get(Campaign, camp.id)
        c.batch_approved = True
        s.add(c)
        s.commit()
        assert send_campaign(s, camp.id, services)["sent"] == 2
    assert seen == [0, 1]


# 3 – a CSV consent never moves to a different address
def test_merge_keeps_consent_with_its_own_address():
    osm = cand(name="X GmbH", website="https://x.de", email="info@x.de", source="openstreetmap")
    csv = cand(name="X GmbH", website="https://www.x.de", email="chef@x.de", legal_basis="consent", source="csv")
    merged = merge_candidates([osm, csv])
    assert len(merged) == 1
    contacts = {c.value: c.legal_basis for c in _contacts_for(1, merged[0], None, None, [])}
    assert contacts == {"info@x.de": "none", "chef@x.de": "consent"}


# 4 – a new run needs a new batch approval
@respx.mock
def test_rerun_resets_batch_approval(settings):
    mock_web()
    with TestClient(create_app(settings, services=make_services())) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        client.post(f"/api/campaigns/{cid}/approve-batch")
        client.post(f"/api/campaigns/{cid}/run")
        assert client.get(f"/api/campaigns/{cid}").json()["batch_approved"] is False


# 5 – postings without employer website: apply via the posting; never auto-mail job-board addresses
def test_job_without_website_gets_posting_as_form():
    c = cand(name="Y AG", source="arbeitsagentur", source_url="https://www.arbeitsagentur.de/jobsuche/jobdetail/1", legal_basis="job_posting")
    contacts = _contacts_for(1, c, None, "job_posting", [])
    assert [(k.kind, k.value) for k in contacts] == [("form", "https://www.arbeitsagentur.de/jobsuche/jobdetail/1")]


def test_the_web_agency_is_no_contact():
    from reachpilot.agent.research import OrgFacts

    facts = OrgFacts(summary="s", emails=["info@webagentur.de", "kanzlei@recht.de"])
    c = cand(name="Kanzlei", website="https://www.recht.de", source="openstreetmap")
    assert [k.value for k in _contacts_for(1, c, facts, None, []) if k.kind == "email"] == ["kanzlei@recht.de"]
    only = facts.model_copy(update={"emails": ["kanzlei@t-online.de"]})
    assert [k.value for k in _contacts_for(1, c, only, None, []) if k.kind == "email"] == ["kanzlei@t-online.de"]


def test_emails_on_shared_job_board_domains_ignored():
    from reachpilot.agent.research import OrgFacts

    c = cand(name="Y AG", source="arbeitsagentur", source_url="https://ba/1", raw={"job_url": "https://jobs.smartrecruiters.com/Y/1"})
    facts = OrgFacts(summary="s", emails=["support@smartrecruiters.com", "jobs@y-ag.de"])
    contacts = _contacts_for(1, c, facts, "job_posting", ["https://jobs.smartrecruiters.com/Y/1"])
    emails = [k.value for k in contacts if k.kind == "email"]
    assert emails == ["jobs@y-ag.de"]


# 6 – body claims about the sender are checked too
CHUNKS_TEXT = "Zwei Jahre Erfahrung als Java-Backend-Entwickler mit Spring Boot und PostgreSQL."


def test_invented_skill_in_body_triggers_regeneration():
    from reachpilot.agent.research import OrgFacts
    from reachpilot.models import Chunk

    bad = Draft(
        subject="s",
        body="Ich habe 5 Jahre Erfahrung mit Kubernetes und Terraform.",
        call_script="c",
        form_text="f",
        linkedin_text="l",
        claims_used=[],
    )
    good = Draft(
        subject="s",
        body="Ich habe zwei Jahre Erfahrung mit Spring Boot. Ich freue mich auf Ihre Antwort.",
        call_script="c",
        form_text="f",
        linkedin_text="l",
        claims_used=[],
    )
    outputs = [bad, good]
    llm = FakeLLM({Letter: lambda u: outputs.pop(0)})
    p = TargetProfile(mode="sales", offer_summary="Backend-Entwicklung")
    write_message(p, cand(name="Z"), OrgFacts(summary="s"), [Chunk(document_id=1, text=CHUNKS_TEXT)], llm, "A")
    assert len(llm.calls) == 2 and "Kubernetes" in llm.calls[1][1]


# 7 – same organisation with and without website is one organisation
def test_merge_matches_name_city_when_only_one_has_website():
    a = cand(name="Müller GmbH", website="https://mueller.de")
    b = cand(name="Mueller", phone="069 1")
    merged = merge_candidates([a, b])
    assert len(merged) == 1 and merged[0].phone == "069 1"


@respx.mock
def test_rerun_skips_same_org_found_without_website(settings):
    mock_web()
    services = make_services()
    with TestClient(create_app(settings, services=services)) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        services.sources["arbeitsagentur"].cands = [cand(name="Sole", city="Frankfurt am Main")]
        client.post(f"/api/campaigns/{cid}/run")
        assert len(client.get(f"/api/campaigns/{cid}").json()["organisations"]) == 2


# 8 – only http(s) links
def test_non_http_website_dropped():
    assert cand(website="javascript:alert(1)").website is None
    assert cand(website="www.ok.de").website == "https://www.ok.de"


def test_org_page_never_renders_javascript_href(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        engine = client.app.state.engine
        with Session(engine) as s:
            camp = Campaign(mode="sales", description="d", status="ready")
            s.add(camp)
            s.commit()
            org = Organisation(campaign_id=camp.id, name="Evil", website="javascript:alert(1)", dedupe_key="e")
            s.add(org)
            s.commit()
            s.add(Score(organisation_id=org.id, value=0.1))
            s.add(Contact(organisation_id=org.id, kind="form", value="javascript:alert(2)", source_url="javascript:x"))
            s.commit()
            oid = org.id
        html = client.get(f"/orgs/{oid}").text
        assert 'href="javascript' not in html


# 9 – user data never goes into git
def test_gitignore_covers_user_data():
    from pathlib import Path

    rules = (Path(__file__).parents[1] / ".gitignore").read_text().split()
    assert "data/user/" in rules and "build/" in rules


# minor, re-graded: switching to the email channel needs a fresh approval
@respx.mock
def test_channel_switch_to_email_requires_new_approval(settings):
    mock_web()
    FakeSMTP.sent.clear()
    with TestClient(create_app(settings, services=make_services())) as client:
        cid = client.post("/api/campaigns", json={"mode": "sales", "description": "x"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        off = next(o for o in client.get(f"/api/campaigns/{cid}").json()["organisations"] if o["name"] == "Offline AG")
        client.post(f"/api/messages/{off['message']['id']}/approve")
        email = next(c for c in off["contacts"] if c["kind"] == "email")
        client.patch(f"/api/contacts/{email['id']}", json={"legal_basis": "consent"})
        assert client.post(f"/api/campaigns/{cid}/send").json()["sent"] == 0
