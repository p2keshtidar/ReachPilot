from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.app import create_app
from reachpilot.models import Campaign, Message, Organisation, Score
from reachpilot.send.policy import UWG_REASON
from tests.test_pipeline import make_services


def seeded(settings):
    app = create_app(settings, services=make_services())
    client = TestClient(app)
    client.__enter__()
    with Session(app.state.engine) as s:
        camp = Campaign(mode="sales", description="Reservierungssystem für Restaurants", status="ready")
        s.add(camp)
        s.commit()
        org = Organisation(campaign_id=camp.id, name="Trattoria Sole", city="Frankfurt", dedupe_key="sole")
        s.add(org)
        s.commit()
        s.add(Score(organisation_id=org.id, value=0.8, reasons_json='["In deiner Region"]'))
        s.add(Message(organisation_id=org.id, channel="email", subject="Hallo", body="Text", status="blocked", block_reason=UWG_REASON))
        s.commit()
        return client, camp.id, org.id


def test_start_page(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        r = client.get("/")
    assert r.status_code == 200 and "Was möchtest du erreichen?" in r.text


def test_start_page_english(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        r = client.get("/?lang=en")
        assert "What do you want to achieve?" in r.text
        assert "What do you want to achieve?" in client.get("/").text  # remembered via cookie


def test_form_creates_campaign_and_redirects(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        r = client.post("/campaigns", data={"mode": "sales", "description": "Ich verkaufe Websites"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/campaigns/")


def test_empty_description_shows_error(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        r = client.post("/campaigns", data={"mode": "sales", "description": "  "})
        assert r.status_code == 422 and "Beschreibe" in r.text


def test_campaign_page_lists_orgs_and_legal_notice(settings):
    client, cid, _ = seeded(settings)
    r = client.get(f"/campaigns/{cid}")
    assert r.status_code == 200 and "Trattoria Sole" in r.text and "§ 7 UWG" in r.text


def test_org_page_shows_block_reason(settings):
    client, _, oid = seeded(settings)
    r = client.get(f"/orgs/{oid}")
    assert r.status_code == 200 and "Keine Einwilligung" in r.text


def test_documents_and_settings_pages(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        assert client.get("/documents").status_code == 200
        r = client.get("/settings")
        assert r.status_code == 200 and "fake" in r.text


def test_unknown_campaign_404(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        assert client.get("/campaigns/999").status_code == 404
