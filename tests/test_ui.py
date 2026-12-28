import re
from pathlib import Path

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
    assert r.status_code == 200 and "Wen willst du erreichen?" in r.text


def test_without_a_chosen_goal_the_sentence_decides(settings):
    """Whoever is faster than the suggestions looked for customers, and a urologist became a list of hospitals to sell to."""
    app = create_app(settings, services=make_services())
    with TestClient(app) as client:
        for text, goal in (("Urologe in Frankfurt", "firms-person-praxis-finden"), ("Irish Pub in Frankfurt", "firms-person-tisch-reservieren")):
            page = client.post("/campaigns", data={"concept": "", "description": text}, follow_redirects=False)
            with Session(app.state.engine) as s:
                camp = s.get(Campaign, int(page.headers["location"].rsplit("/", 1)[1]))
                assert camp.concept.startswith(goal) and camp.mode == "inquiry"


def test_start_page_english(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        r = client.get("/?lang=en")
        assert "Who do you want to reach?" in r.text
        assert "Who do you want to reach?" in client.get("/").text  # remembered via cookie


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


def test_only_the_3d_town_stops_the_page_from_scrolling():
    """The drawn town once had a group with the class of the real one, and no page could be scrolled any more."""
    static = Path(__file__).resolve().parents[1] / "reachpilot/static"
    css = (static / "app.css").read_text(encoding="utf-8")
    rules = re.findall(r"([^{}]+)\{[^{}]*overflow(?:-y)?: hidden", css)
    still = [rule for rule in rules if re.search(r"(?:^|[\s,])(?:html|body)[^\s,]*\s*$", rule.strip())]
    assert [rule.strip().split("\n")[-1] for rule in still] == ["body:has(#city), body:has(#street)"]
    assert 'id="city"' not in (static / "scene.js").read_text(encoding="utf-8")
    pages = {p.name: p.read_text(encoding="utf-8") for p in (static.parent / "templates").glob("*.html")}
    assert [name for name, page in sorted(pages.items()) if 'id="city"' in page or 'id="street"' in page] == ["city.html", "spot.html", "street.html"]


def test_only_the_light_of_the_town_makes_the_page_dark():
    css = (Path(__file__).parents[1] / "reachpilot/static/app.css").read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in css  # travel.js reads it and says "night", so that the sun can be dragged up again
    assert ':root:where([data-time="night"])' in css
