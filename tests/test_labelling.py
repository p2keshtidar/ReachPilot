"""Blind rating page and the evaluation on rated results."""

import json
import re

import numpy as np
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.fit import Fit
from reachpilot.app import create_app
from reachpilot.db import init_db
from reachpilot.models import BlindRating, Campaign, FitResult, Organisation, Score
from scripts.evaluate_real import load, precision_at_k, report
from tests.test_pipeline import make_services


def fill(session, n=24):
    camp = Campaign(mode="job_application", description="x", status="ready")
    session.add(camp)
    session.commit()
    for i in range(n):
        org = Organisation(
            campaign_id=camp.id, name=f"Geheim {i} AG", title=f"Stelle {i}", source="t", dedupe_key=str(i), raw_json=json.dumps({"position": i})
        )
        session.add(org)
        session.commit()
        good = i % 3 == 0
        session.add(Score(organisation_id=org.id, value=0.987, features_json=json.dumps([0.5, 0.2, 1, 1, 0, 0, float(good)])))
        session.add(FitResult(organisation_id=org.id, data_json=Fit(value=0.9 if good else 0.2).model_dump_json()))
    session.commit()
    return camp.id


def test_label_page_hides_score_and_walks_through(settings):
    app = create_app(settings, services=make_services())
    with TestClient(app) as client:
        with Session(app.state.engine) as s:
            cid = fill(s, 2)
        page = client.get(f"/campaigns/{cid}/label").text
        assert "0 / 2" in page and "99" not in re.sub(r"\?v=\d+", "", page) and "0.98" not in page
        for org in client.get(f"/api/campaigns/{cid}").json()["organisations"]:
            client.post(f"/api/orgs/{org['id']}/feedback", json={"label": 1})  # a thumb on the result list is not blind
        assert "0 / 2" in client.get(f"/campaigns/{cid}/label").text
        for org in client.get(f"/api/campaigns/{cid}").json()["organisations"]:
            client.post(f"/api/orgs/{org['id']}/feedback", json={"label": 1, "blind": True})
        assert "Alles bewertet" in client.get(f"/campaigns/{cid}/label").text


def test_evaluation_report_has_totals_only():
    with Session(init_db("sqlite://")) as s:
        cid = fill(s)
        for org in s.exec(select(Organisation)).all():
            s.add(BlindRating(organisation_id=org.id, label=int(json.loads(org.raw_json)["position"] % 3 == 0)))
        s.commit()
        y, methods = load(s, cid)
    text = report(y, methods, "job_application", "m")
    assert len(y) == 24 and "24 results rated by hand, 8 of them" in text and "Geheim" not in text
    assert "rules + criteria check by the LLM | 1.00 |" in text


def test_precision_with_ties_is_the_average():
    assert precision_at_k(np.array([1, 0, 0, 1]), np.ones(4), 2) == 0.5
