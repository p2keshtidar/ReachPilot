"""Standing searches run once a day and tell only what is new."""

from datetime import timedelta

import respx
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot import watch
from reachpilot.app import create_app
from reachpilot.models import Campaign
from reachpilot.sources.base import Candidate
from tests.test_pipeline import make_services, mock_web


def campaign(client, campaign_id):
    with Session(client.app.state.engine) as s:
        return s.get(Campaign, campaign_id)


@respx.mock
def test_only_new_matches_are_reported(settings):
    mock_web()
    with TestClient(create_app(settings, services=make_services())) as client:
        cid = client.post("/api/campaigns", json={"mode": "job_application", "description": "Werkstudent Python"}).json()["id"]
        client.post(f"/api/campaigns/{cid}/run")
        assert watch.run_due(client.app) == 0  # nobody asked for it
        client.put(f"/api/campaigns/{cid}/watch", json={"on": True})
        assert watch.run_due(client.app) == 0  # ran a moment ago
        assert "Neu gefunden" not in client.get("/today").text

        with Session(client.app.state.engine) as s:  # a day later there is one more posting
            camp = s.get(Campaign, cid)
            camp.last_run = (watch.now() - timedelta(days=1)).isoformat()
            camp.batch_approved = True
            s.add(camp)
            s.commit()
        client.app.state.services.sources["arbeitsagentur"].cands.append(
            Candidate(name="Neu GmbH", title="Werkstudent KI", source="t", source_url="t#9")
        )
        try:
            assert watch.run_due(client.app) == 1
        finally:
            client.app.state.services.sources["arbeitsagentur"].cands.pop()
        assert campaign(client, cid).batch_approved is False  # nobody has seen the new ones yet
        assert "1 neuer Treffer" in client.get("/today").text and 'class="count">1<' in client.get("/documents").text
        page = client.get(f"/campaigns/{cid}").text
        assert page.count('class="tag fresh"') == 1 and "Neu GmbH" in page
        assert "Neu gefunden" not in client.get("/today").text  # seen now
        assert client.get(f"/campaigns/{cid}").text.count('class="tag fresh"') == 0


def test_switching_off(settings):
    with TestClient(create_app(settings, services=make_services())) as client:
        with Session(client.app.state.engine) as s:
            s.add(Campaign(mode="sales", description="x", status="ready", watch=True, last_run="2026-01-01T00:00:00"))
            s.add(Campaign(mode="audience", description="y", status="ready"))
            s.commit()
            assert watch.due(s) == [1]
        client.put("/api/campaigns/1/watch", json={"on": False})
        assert campaign(client, 1).watch is False
        assert client.put("/api/campaigns/2/watch", json={"on": True}).status_code == 404
