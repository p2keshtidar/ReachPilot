from fastapi.testclient import TestClient
from sqlalchemy import inspect

from reachpilot.app import create_app


def test_health(settings):
    with TestClient(create_app(settings)) as client:
        r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_tables_created(settings):
    app = create_app(settings)
    with TestClient(app):
        names = inspect(app.state.engine).get_table_names()
    for t in ("campaign", "organisation", "contact", "research", "score", "feedback", "message", "document", "chunk"):
        assert t in names
