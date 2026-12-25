"""Work for customers: only sources whose terms allow it, a map file of our own, and a report to hand over."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.app import create_app
from reachpilot.models import Campaign, Contact, Organisation, Score, Track
from reachpilot.profile import TargetProfile
from reachpilot.services import make_services
from reachpilot.settings import Settings
from reachpilot.sources.own_map import OwnMap, matches, worth_keeping, write

PLACES = [
    ("node", 1, 49.99, 8.25, {"name": "Elektro Muster", "craft": "electrician", "website": "https://muster.example"}),
    ("way", 2, 50.0, 8.26, {"name": "Beispiel Gebäudereinigung", "office": "company"}),
    ("node", 3, 50.0, 8.27, {"name": "Vereinigung Beispiel", "office": "association"}),
    ("node", 4, 52.5, 13.4, {"name": "Elektro Fern", "craft": "electrician"}),
]


@pytest.fixture
def own(tmp_path):
    file = tmp_path / "places.db"
    assert write(file, PLACES, [("Neustadt", 49.35, 8.14, 53000), ("Neustadt", 48.0, 9.0, 900)], "2026-12-25") == 4
    return OwnMap(file)


def find(own, kind, **more):
    return own.search_quick(TargetProfile(mode="inquiry", offer_summary="x", industries=[kind], regions=["Mainz"], **more), 50)


def test_the_own_map_needs_no_server(own):
    found = find(own, "Elektriker", radius_km=10)
    assert [(c.name, c.website, c.source_url) for c in found] == [
        ("Elektro Muster", "https://muster.example", "https://www.openstreetmap.org/node/1")
    ]
    assert [c.name for c in find(own, "Reinigung", radius_km=10)] == ["Beispiel Gebäudereinigung"]  # its name gives it away
    assert own.day == "2026-12-25" and own.count(TargetProfile(offer_summary="x", industries=["Elektriker"], regions=["Mainz"])) == 1


def test_towns_of_the_same_name(own):
    assert own.position("Neustadt") == (49.35, 8.14) and own.position("Quatschhausen") is None and own.is_town("Frankfurt")


def test_rules_mean_the_same_as_on_the_server():
    tags = {"name": "Dach Muster", "craft": "roofer", "office": "company"}
    assert matches('["craft"~"^(roofer|tiler)$"]', tags) and matches('["office"]["name"~"dach",i]', tags) and not matches('["craft"="tiler"]', tags)
    assert worth_keeping(tags) and not worth_keeping({"craft": "roofer"}) and not worth_keeping({"name": "Weg", "highway": "path"})


def test_customers_get_allowed_sources_only(tmp_path):
    def names(**more):
        return set(make_services(Settings(_env_file=None, data_dir=str(tmp_path), **more)).sources)

    missing = str(tmp_path / "none.db")
    write(tmp_path / "own.db", PLACES, [])
    assert names(business=True, places_db=missing) == {"vergabe", "ausschreibungen", "cordis"}
    assert names(business=True, places_db=str(tmp_path / "own.db")) == {"vergabe", "ausschreibungen", "cordis", "openstreetmap"}
    assert {"arbeitsagentur", "arbeitnow", "openstreetmap"} <= names(places_db=missing)


def test_the_report_counts_and_promises_nothing(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as client, Session(app.state.engine) as s:
        p = TargetProfile(mode="sales", offer_summary="Gerüste")
        camp = Campaign(mode="sales", description="Wir vermieten Gerüste", profile_json=p.model_dump_json(), status="ready")
        camp.progress = "Start\nvergabe: 41 Treffer\nFertig"
        s.add(camp)
        s.commit()
        for n, name in enumerate(("Bau Eins", "Bau Zwei", "Bau Drei")):
            won = {"kind": "award", "title": "Neubau einer Schule", "buyer": "Stadt", "day": "2026-12-01", "strength": 0.9}
            org = Organisation(
                campaign_id=camp.id, name=name, source="vergabe", source_url=f"https://amt.example/{n}", raw_json=json.dumps({"occasion": won})
            )
            org.dedupe_key = org.name_key = name
            s.add(org)
            s.commit()
            s.add_all(
                [Score(organisation_id=org.id, value=0.9 - n / 10), Contact(organisation_id=org.id, kind="address", value="Weg 1, 55116 Mainz")]
            )
        s.add(Track(organisation_id=1, state="answered"))
        s.commit()
        page = client.get(f"/campaigns/{camp.id}/report?top=2").text
        assert "Bau Eins" in page and "Bau Drei" not in page and "Neubau einer Schule" in page and "https://amt.example/0" in page
        assert (
            "Gefunden: <b>41</b>. Ausgewählt: <b>2</b>, davon mit aktuellem Anlass: <b>2</b>" in page
            and "Antworten: <b>1</b>" in page
            and "CC0" in page
        )
        assert client.get("/campaigns/99/report").status_code == 404
