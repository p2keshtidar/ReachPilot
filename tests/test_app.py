import tomllib
from pathlib import Path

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


def test_an_installed_package_has_all_its_files():
    """pip installs only what pyproject.toml names: without phrases.txt the start page would not work."""
    root = Path(__file__).resolve().parents[1]
    patterns = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["reachpilot"]
    package = root / "reachpilot"
    needed = {p for p in package.rglob("*") if p.is_file() and p.suffix != ".py" and "__pycache__" not in p.parts}
    assert needed <= {p for pattern in patterns for p in package.glob(pattern)}
