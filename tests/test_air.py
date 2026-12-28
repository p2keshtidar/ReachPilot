"""The town from above: which survey office is asked, that a photo is asked for once, and that every page names whose photo it shows."""

import json
import math
import re

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from reachpilot.air import OFFICES, ROUND, Air, _blocks, _state, credits, offices
from reachpilot.app import create_app
from reachpilot.city import tile_at
from reachpilot.settings import Settings
from tests.test_pipeline import make_services

JPG = httpx.Response(200, content=b"\xff\xd8photo", headers={"content-type": "image/jpeg"})
FRANKFURT = tile_at((50.1109, 8.6821))


@pytest.mark.parametrize(
    "town,point,first",
    [
        ("Göttingen", (51.5334, 9.9355), "ni"),
        ("Mainz", (50.0012, 8.2763), "rp"),
        ("Köln", (50.9384, 6.9599), "nw"),
        ("Berlin", (52.5200, 13.4050), "bb"),
        ("Bremen", (53.0758, 8.8072), "hb"),
        ("Rostock", (54.0887, 12.1405), "mv"),
        ("Helgoland", (54.1800, 7.8800), "sh"),
        ("Wien", (48.2085, 16.3721), "at"),
        ("Zürich", (47.3769, 8.5417), "ch"),
    ],
)
def test_who_has_photographed_a_town(town, point, first):
    assert offices(*tile_at(point))[0] == first


def test_at_a_border_both_sides_are_asked():
    assert set(offices(*tile_at((49.4875, 8.4660)))) == {"bw", "rp", "he"}  # Mannheim
    assert offices(*tile_at((48.3984, 9.9916))) == ("bw", "by")  # Ulm
    assert offices(*tile_at((54.9, 6.2))) == ()  # the open sea


def test_every_state_has_postal_codes_and_no_block_belongs_to_two():
    blocks = _blocks()
    assert {state for *_, state in blocks} == set(OFFICES) - {"at", "ch"}
    inside = [(a, b) for a, b in zip(blocks, blocks[1:], strict=False) if b[0] <= a[1]]
    assert inside == []
    assert [_state("DE", c) for c in ("60311", "10115", "28195", "97896", "01053")] == ["he", "bb", "hb", "by", "sn"] and _state("AT", "1010") == "at"


def test_what_an_office_is_asked_for():
    lat, lon, n = 50.1109, 8.6821, 2**17
    height = math.asinh(math.tan(math.radians(lat))) / math.pi  # 1 at the top of the map, -1 at the bottom
    url = OFFICES["he"].url(17, int((lon + 180) / 360 * n), int((1 - height) / 2 * n))
    west, south, east, north = map(float, re.search(r"BBOX=([^&]+)", url)[1].split(","))
    assert west < lon / 180 * ROUND < east and south < height * ROUND < north
    assert east - west == pytest.approx(305.748, abs=0.01) and north - south == pytest.approx(305.748, abs=0.01)
    assert "WIDTH=768&HEIGHT=768" in url and "CRS=EPSG:3857" in url
    assert OFFICES["ch"].url(17, 5, 6).endswith("/17/5/6.jpeg")
    assert OFFICES["at"].url(17, 5, 6).endswith("/17/6/5.jpeg")  # Vienna counts the rows first


def test_every_office_is_named_with_the_licence_it_asks_for():
    named = credits()
    assert set(named) == set(OFFICES) and not any("{" in by for by in named.values())
    assert all(re.search(r"dl-de/|CC BY 4\.0|HVBG|swisstopo", by) for by in named.values())


@respx.mock
def test_a_photo_is_asked_for_once(tmp_path):
    asked = respx.get(url__startswith=OFFICES["he"].address).mock(return_value=JPG)
    air = Air(httpx.Client(), tmp_path / "air")
    x, y = FRANKFURT
    assert air.photo(17, x * 8, y * 8) == ("he", b"\xff\xd8photo", 0) == air.photo(17, x * 8, y * 8) and asked.call_count == 1
    assert air.photo(13, x // 2, y // 2)[0] == "he" and asked.call_count == 2
    with pytest.raises(IndexError):
        air.photo(17, x * 8, y * 8, 3)


@respx.mock
def test_an_error_message_is_no_photo(tmp_path):
    respx.get(url__startswith=OFFICES["he"].address).mock(return_value=httpx.Response(200, text="<xml/>", headers={"content-type": "text/xml"}))
    with pytest.raises(ValueError):
        Air(httpx.Client(), tmp_path).photo(14, *FRANKFURT)
    assert not list(tmp_path.glob("*"))


@respx.mock
def test_the_page_gets_the_photo_and_whose_it_is(settings, tmp_path):
    respx.get(url__startswith=OFFICES["he"].address).mock(side_effect=[JPG, httpx.Response(500)])
    services = make_services()
    services.air = Air(httpx.Client(), tmp_path)
    x, y = FRANKFURT
    with TestClient(create_app(settings, services=services)) as c:
        r = c.get(f"/api/air/14/{x}/{y}")
        assert r.content == JPG.content and (r.headers["x-office"], r.headers["x-others"]) == ("he", "0") and "max-age" in r.headers["cache-control"]
        assert c.get(f"/api/air/14/{x + 1}/{y}").status_code == 502
        for wrong in (f"14/{x}/{y}?n=3", f"14/{x}/{y}?n=9", f"12/{x // 4}/{y // 4}", f"20/{x * 64}/{y * 64}", "14/99999/1", "14/8700/5000"):
            assert c.get(f"/api/air/{wrong}").status_code == 404, wrong


def test_the_demo_stays_a_drawing(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        page = c.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
        c.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
        town = c.get(f"{page.url.path}/city").text
        assert json.loads(re.search(r'id="city-data">(.*?)</script>', town, re.S)[1])["air"] is None and 'data-act="photo"' not in town
        assert c.get("/api/air/14/8587/5548").status_code == 404
