"""Where is something missing? A small invented town, and the middle of Frankfurt from the demo."""

import json
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.city import facts
from reachpilot.settings import Settings
from reachpilot.spots import CELL, FEATURES, GRID, TRADES, WANTED, Area, Finder, explain, learned, share, texture
from reachpilot.talk import opening
from tests.test_city import BLOCK, TILE, layer, part, pen, varint


def town(cafes=()) -> Area:
    """Two equal quarters with shops, one in the west and one in the east, and a river between them."""
    zero = np.zeros((GRID, GRID))
    area = Area((50.0, 8.0), zero.copy(), zero.copy(), zero.copy(), [])
    for x in (30, 95):
        area.floor[50:80, x - 12 : x + 12] = 2000
        for i in range(8):
            area.places += [("restaurant", x + i % 3, 60 + i, f"Lokal {x}-{i}"), ("clothes", x - i % 3, 62 + i, ""), ("bus_stop", x, 65, "Markt")]
        area.streets.append((f"Straße {x}", x + 0.5, 62.5))
    area.places += [("cafe", x, y, f"Café {i}") for i, (x, y) in enumerate(cafes)]
    return area


def test_the_quarter_without_a_cafe_wins():
    found = Finder(town([(30.5, 60.5), (31.5, 64.5), (28.5, 62.5), (33.5, 66.5)]), "cafe")
    best = found.report().best
    assert best[0].x > 64 and best[0].rivals == 0 and best[0].street == "Straße 95"
    west = found.closest(found.area.point(30.5, 70.5))
    assert west.rivals >= 3 and west.room < best[0].room
    assert found.closest(found.area.point(64, 64)) is None  # the river


def test_suggestions_keep_their_distance():
    r = Finder(town([(95.5, 62.5)]), "cafe").report(many=4, apart=300, distance=130)
    for i, a in enumerate(r.best):
        assert np.hypot(a.x - 95.5, a.y - 62.5) * CELL >= 130
        assert all(np.hypot(a.x - b.x, a.y - b.y) * CELL >= 300 for b in r.best[:i])


def test_competitors_share_the_people():
    area, cell = town(), np.array([[62, 30]])
    alone = share(area, TRADES["cafe"], np.zeros((0, 2)), cell)[0]
    one = share(area, TRADES["cafe"], np.array([[62, 30]]), cell)[0]
    two = share(area, TRADES["cafe"], np.array([[62, 30], [62, 31]]), cell)[0]
    far = share(area, TRADES["cafe"], np.array([[62, 95]]), cell)[0]
    assert alone > one > two and far > one and one > alone / 2.2


def test_the_reasons_are_the_numbers():
    r = Finder(town([(30.5, 60.5), (31.5, 64.5)]), "cafe").report()
    text = explain(r.best[0], r)
    assert "noch keins auf der Karte" in text and "Am nächsten liegt Café" in text and "Lokal" in text
    assert "none on the map" in explain(r.best[0], r, "en")
    assert len(texture(r)) == GRID * GRID


def test_every_trade_has_learned_weights():
    model = learned()
    assert model["features"] == FEATURES and set(model["trades"]) == set(TRADES)
    assert all(len(w["weights"]) == len(FEATURES) and 0.5 < w["auc"] < 1 for w in model["trades"].values())
    assert not set(model["towns"]) & set(model["tested"])


def test_what_the_finder_reads_from_a_square():
    pole = layer("poi", 1, varint(1 | 1 << 3) + varint(200) + varint(200), subclass="cafe", name="Café Nord")
    outside = layer("poi", 1, varint(1 | 1 << 3) + varint(9000) + varint(200), subclass="cafe", name="Nebenan")
    street = layer("transportation_name", 2, pen([(0, 500), (900, 500)], close=False), name="Lange Straße", **{"class": "minor"})
    f = facts(TILE + pole + outside + street, WANTED)
    assert f["houses"] == [[200, 200, 30000, 5]]  # the courtyard is not floor
    assert f["places"] == [["cafe", 100, 100, "Café Nord"]] and f["names"][0][0] == "Lange Straße" and f["main"]
    assert part and BLOCK


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        yield c


def test_the_page_colours_a_real_town(client):
    assert "Was willst du eröffnen?" in client.get("/spot").text
    page = client.get("/spot?trade=cafe&place=Frankfurt am Main").text
    data = json.loads(re.search(r'id="city-data">(.*?)</script>', page, re.S)[1])
    assert len(data["matches"]) == 3 and len(data["rivals"]) > 50 and len(data["heat"]) > 20000 and data["matches"][0]["why"].startswith("Rund")
    lat, lon = data["matches"][1]["point"]
    here = client.get("/api/spot", params={"trade": "cafe", "place": "Frankfurt am Main", "lat": lat, "lon": lon}).json()
    assert here["name"] == data["matches"][1]["name"] and here["score"] == data["matches"][1]["score"]
    assert client.get("/api/spot?trade=cafe&place=Frankfurt am Main&lat=10&lon=10").status_code == 404
    unknown = client.get("/spot?trade=cafe&place=Gibtesnichthausen")
    assert unknown.status_code == 422 and "kenne ich nicht" in unknown.text
    assert "nur als groben Hinweis" in client.get("/spot?trade=tierarzt&place=Frankfurt am Main").text  # the model says when it knows little


def test_the_assistant_finds_the_page(client):
    assert opening("Wo in Freiburg fehlt noch ein Café?") == "cafe" and opening("Wo ist mein Hund") == ""
    a = client.post("/api/talk", json={"text": "Wo in Freiburg fehlt noch ein Café?"}).json()
    assert a["go"] == "/spot?trade=cafe&place=Freiburg+im+Breisgau" or a["go"] == "/spot?trade=cafe&place=Freiburg" or a["asking"] == "spot"
    b = client.post("/api/talk", json={"text": "Wo lohnt sich eine Bäckerei?"}).json()
    assert b["asking"] == "spot"
    assert (
        client.post("/api/talk", json={"text": "Kassel", "asking": "spot", "concept": b["concept"]}).json()["go"]
        == "/spot?trade=baeckerei&place=Kassel"
    )
