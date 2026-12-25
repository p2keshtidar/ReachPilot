"""The real town: reading map squares, keeping them, and the page that flies over them."""

import json
import re

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.city import PAVED, SOURCE, City, _middle, _raise, drawing, layers, tile_at
from reachpilot.settings import Settings


def varint(n: int) -> bytes:
    out = b""
    while n > 0x7F:
        out, n = out + bytes([n & 0x7F | 0x80]), n >> 7
    return out + bytes([n])


def part(field: int, value: int | bytes) -> bytes:
    return varint(field << 3) + varint(value) if isinstance(value, int) else varint(field << 3 | 2) + varint(len(value)) + value


def pen(*rings: list[tuple[int, int]], close: bool = True) -> bytes:
    """Points as the format wants them: every one counted from the one before, signs folded away."""
    out, x, y = [], 0, 0
    fold = lambda v: (v << 1) ^ (v >> 31)  # noqa: E731
    for ring in rings:
        for i, (a, b) in enumerate(ring):
            if i < 2:
                out.append(1 | 1 << 3 if i == 0 else 2 | (len(ring) - 1) << 3)
            out += [fold(a - x), fold(b - y)]
            x, y = a, b
        if close:
            out.append(7 | 1 << 3)
    return b"".join(varint(v) for v in out)


def layer(name: str, kind: int, geometry: bytes, /, **props) -> bytes:
    keys = b"".join(part(3, k.encode()) for k in props)
    values = b"".join(part(4, part(1, v.encode()) if isinstance(v, str) else part(5, v)) for v in props.values())
    tags = b"".join(varint(i) + varint(i) for i in range(len(props)))
    return part(3, part(1, name.encode()) + part(2, part(2, tags) + part(3, kind) + part(4, geometry)) + keys + values)


BLOCK = [(100, 100), (300, 100), (300, 300), (100, 300)]
YARD = [(150, 150), (150, 250), (250, 250), (250, 150)]
TILE = (
    layer("building", 3, pen(BLOCK, YARD), render_height=17, render_min_height=0)
    + layer("transportation", 2, pen([(0, 500), (4000, 520)], close=False), **{"class": "primary"})
    + layer("transportation", 2, pen([(0, 600), (4000, 620)], close=False), **{"class": "primary", "brunnel": "tunnel"})
    + layer("water", 3, pen([(1000, 1000), (2000, 1000), (2000, 2000)]))
    + layer("landcover", 3, pen([(3000, 3000), (3500, 3000), (3500, 3500)]), **{"class": "wood"})
)


def test_a_square_is_read_without_a_library():
    found = layers(TILE)
    assert found["building"][0][1] == {"render_height": 17, "render_min_height": 0}
    d = drawing(TILE)
    assert d["houses"] == [[17.0, 0.0, [[v for p in BLOCK for v in p], [v for p in YARD for v in p]]]]  # the courtyard stays open
    assert d["streets"] == [[12, 0, [0, 500, 4000, 520]]]  # nobody sees the tunnel
    assert len(d["water"]) == 1 and d["green"][0][0] == 2


def test_names_run_along_their_street():
    assert _middle([0, 0, 100, 0, 100, 300]) == (100, 100, -90)  # halfway along the bend, not halfway through the list
    assert _middle([0, 0, 200, -200]) == (100, -100, 45) and _middle([200, -200, 0, 0])[2] == 45  # never upside down
    assert _middle([7, 7, 7, 7]) == (7, 7, 0)


def test_squares_streets_on_foot_landmarks_and_numbers():
    market = [(500, 500), (900, 500), (900, 900)]
    d = drawing(
        layer("transportation", 3, pen(market), **{"class": "path", "subclass": "pedestrian"})
        + layer("transportation", 2, pen([(0, 0), (800, 0)], close=False), **{"class": "path", "subclass": "pedestrian"})
        + layer("transportation_name", 2, pen([(0, 0), (800, 0)], close=False), **{"class": "path", "subclass": "pedestrian", "name": "Marktgasse"})
        + layer("transportation_name", 2, pen([(0, 0), (800, 0)], close=False), **{"class": "path", "subclass": "footway", "name": "Steig"})
        + layer("poi", 1, pen([(600, 600)], close=False), **{"class": "place_of_worship", "subclass": "christian", "name": "Dom"})
        + layer("poi", 1, pen([(600, 600)], close=False), **{"class": "shop", "subclass": "bakery", "name": "Backstube"})
        + layer("housenumber", 1, pen([(610, 620)], close=False), housenumber="12a")
        + layer("housenumber", 1, pen([(-5, 620)], close=False), housenumber="99")
    )
    assert d["green"] == [[PAVED, [[v for p in market for v in p]]]] and d["streets"] == [[7, 2, [0, 0, 800, 0]]]
    assert d["names"] == [["Marktgasse", 400, 0, 7, 0]] and d["sights"] == [["Dom", 600, 600, 1]] and d["numbers"] == [["12a", 610, 620]]


def test_a_house_on_the_edge_is_drawn_once():
    over = [(4000, 100), (4150, 100), (4150, 200), (4000, 200)]  # its middle lies in this square
    beyond = [(4060, 100), (4159, 100), (4159, 200), (4060, 200)]  # and this one's in the next
    cut = [(4000, 100), (4160, 100), (4160, 200), (4000, 200)]  # cut off at the margin: both squares draw it
    here = lambda ring: len(drawing(layer("building", 3, pen(ring), render_height=9))["houses"])  # noqa: E731
    assert [here(r) for r in (over, beyond, cut)] == [1, 0, 1]


def test_unknown_heights_follow_the_neighbours():
    square = lambda x, side: [[x, 0, x + side, 0, x + side, side, x, side]]  # noqa: E731
    houses = [[12.0, 0, square(10, 40)], [14.0, 0, square(60, 40)], [15.0, 0, square(110, 40)], [5.0, 0, square(160, 40)], [5.0, 0, square(210, 9)]]
    _raise(houses)
    assert [h[0] for h in houses] == [12.0, 14.0, 15.0, 14.0, 3.2]  # a house among houses, and a shed
    alone = [[6.0, 0, square(0, 40)], [5.0, 3.0, square(0, 40)]]
    _raise(alone)
    assert [h[0] for h in alone] == [9.0, 5.0]  # a part that hangs in the air stays as it is


def test_the_right_square():
    assert tile_at((50.1109, 8.6821)) == (8587, 5548)


@respx.mock
def test_a_square_is_asked_for_only_once(tmp_path):
    respx.get(SOURCE).mock(return_value=httpx.Response(200, json={"tiles": ["https://tiles.example/{z}/{x}/{y}.pbf"]}))
    asked = respx.get("https://tiles.example/14/5/6.pbf").mock(return_value=httpx.Response(200, content=TILE))
    respx.get("https://tiles.example/14/0/0.pbf").mock(return_value=httpx.Response(404))
    city = City(httpx.Client(), tmp_path / "city")
    first = city.square(5, 6)
    assert json.loads(first)["houses"] and city.square(5, 6) == first and asked.call_count == 1
    assert json.loads(city.square(0, 0)) == {k: [] for k in ("houses", "streets", "water", "green", "names", "numbers", "sights")}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        page = c.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
        c.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
        c.search = page.url.path
        yield c


def told(page: str) -> dict:
    return json.loads(re.search(r'id="city-data">(.*?)</script>', page, re.S)[1])


def test_the_page_knows_where_every_match_stands(client):
    assert f"{client.search}/city" in client.get(client.search).text
    data = told(client.get(f"{client.search}/city").text)
    assert len(data["matches"]) >= 3 and data["matches"][0]["rank"] == 1 and abs(data["start"][0] - 50.11) < 0.05
    ids = [m["id"] for m in data["matches"]]
    round_trip = told(client.get(f"{client.search}/city?round={ids[2]},{ids[0]}").text)
    assert [m["id"] for m in round_trip["matches"]] == [ids[2], ids[0]]


def test_the_demo_brings_its_own_town(client):
    square = client.get("/api/city/8587/5548").json()
    assert len(square["houses"]) > 1000 and max(h[0] for h in square["houses"]) > 80
    assert client.get("/api/city/1/1").status_code == 502 and client.get("/api/city/99999/1").status_code == 404


def test_the_results_bring_the_town_along(client):
    page = client.get(client.search).text
    beside = json.loads(re.search(r'id="town-data">(.*?)</script>', page, re.S)[1])
    assert "with-town" in page and beside["part"] is True
    assert beside["matches"] == told(client.get(f"{client.search}/city").text)["matches"]


def test_a_sentence_names_a_town(client):
    def town(text):
        return client.post("/api/goals", json={"text": text}).json().get("town", {}).get("name")

    assert town("Ich suche eine Wohnung in Köln") == "Köln" and town("zahnarzt in mainz") == "Mainz"
    assert town("Wohnung in Neustadt") is None  # there are many
    assert town("Ich möchte mich bei Siemens bewerben") is None and town("Wir suchen Investoren") is None
