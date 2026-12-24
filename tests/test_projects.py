"""One undertaking, several searches."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.app import create_app
from reachpilot.concepts import BY_ID, get
from reachpilot.instant import instant_profile
from reachpilot.models import Campaign, Project
from reachpilot.projects import kinds, recognise, request
from reachpilot.settings import Settings
from tests.test_pipeline import ListSource, make_services


@pytest.fixture
def app(tmp_path):
    services = make_services()
    services.sources["openstreetmap"], services.quick, services.sender_name = ListSource("openstreetmap", []), True, "Alex Demo"
    with TestClient(create_app(Settings(db_url=f"sqlite:///{tmp_path}/t.db", fetch_delay_s=0), services=services)) as client:
        yield client


@pytest.mark.parametrize("part", [p for k in kinds().values() for p in k.parts], ids=lambda p: p.concept)
def test_every_part_becomes_a_complete_search(part):
    said = request(part, "Potsdam", 60, "12. Juni 2027")
    assert part.concept in BY_ID and "{" not in said and "Potsdam" in said and "  " not in said and said.endswith(".")
    assert request(part, "Bonn").count(".") == 1  # nothing about a date that nobody named
    profile = instant_profile(said, get(part.concept).mode, part.concept, lambda name: name == "Potsdam")
    assert profile.regions == ["Potsdam"] and profile.industries


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Wir heiraten im Juni in Potsdam", "hochzeit"),
        ("Ich ziehe nach Leipzig", "umzug"),
        ("Wir möchten unser Haus renovieren", "renovierung"),
        ("Wir bekommen ein Kind", "baby"),
        ("Wir heiraten und suchen einen Fotografen", ""),  # one thing, one search
        ("Unser Wasserhahn tropft", ""),
    ],
)
def test_an_undertaking_is_recognised(text, kind):
    found = recognise(text)
    assert (found.id if found else "") == kind


def test_from_one_sentence_to_several_searches(app):
    assert app.post("/api/goals", json={"text": "Wir heiraten in Potsdam"}).json()["project"]["id"] == "hochzeit"
    form = app.get("/projects/new", params={"kind": "hochzeit", "text": "Wir heiraten in Potsdam mit 60 Gästen"}).text
    assert 'value="Potsdam"' in form and 'value="60"' in form and form.count('name="part"') == 5
    assert app.post("/projects", data={"kind": "hochzeit", "part": ["0"], "place": ""}).status_code == 422
    page = app.post("/projects", data={"kind": "hochzeit", "part": ["0", "2"], "place": "Potsdam", "km": "20", "people": "60"})
    assert page.status_code == 200 and "Hochzeit, Potsdam" in page.text and page.text.count("part-card") == 2
    with Session(app.app.state.engine) as s:
        project, camps = s.exec(select(Project)).one(), s.exec(select(Campaign)).all()
        assert {c.project_id for c in camps} == {project.id} and {c.status for c in camps} == {"ready"}
        assert '"radius_km":20' in camps[0].profile_json and "Platz für 60" in camps[0].profile_json and "Platz für" not in camps[1].profile_json
    start = app.get("/").text
    assert f"/projects/{project.id}" in start and f"/campaigns/{camps[0].id}" not in start
    assert app.delete(f"/api/projects/{project.id}").json() == {"deleted": project.id}
    with Session(app.app.state.engine) as s:
        assert not s.exec(select(Campaign)).all() and app.get(f"/projects/{project.id}").status_code == 404
    assert "Umzug" in app.get("/projects/new").text
