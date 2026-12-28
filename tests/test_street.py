"""Standing in front of a match: free photos of the street, Google where there are none, and no address that leaves this computer unasked."""

import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session

from reachpilot.accounts import google_key
from reachpilot.app import create_app
from reachpilot.city import SOURCE, ZOOM, City, tile_at
from reachpilot.models import Campaign, Organisation
from reachpilot.profile import TargetProfile
from reachpilot.settings import Settings
from reachpilot.street import API, CELL, RIDES, Street, _photo, _ride, cell_at, google, nearest_on
from tests.test_city import TILE
from tests.test_pipeline import make_services

ONE, TWO, THREE = (f"{n}f3e6a5c-1b2d-4c3e-8f90-0123456789ab" for n in (1, 2, 3))
HERE = (50.110900, 8.682100)
KEY = "AIza" + "x" * 35


def feature(number: str = ONE, lat: float = HERE[0], lon: float = HERE[1], **more) -> dict:
    around = more.pop("around", True)
    p = {
        "datetimetz": "2026-03-27T14:03:10+01:00",
        "license": "CC-BY-SA-4.0",
        "view:azimuth": 77,
        "pers:pitch": 3.21,
        "pers:interior_orientation": {"field_of_view": 360} if around else {"field_of_view": 92.4},
        "tiles:tile_matrix_sets": {"geovisio": {"tileMatrix": [{"matrixWidth": 8, "matrixHeight": 4, "tileWidth": 720, "tileHeight": 720}]}},
    }
    return {
        "id": number,
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {k: v for k, v in (p | more).items() if v is not None},
        "providers": [{"name": "somebody", "roles": ["producer"]}],
        "assets": {"sd": {"href": f"https://photos.example/{number}/sd.jpg"}},
        "asset_templates": {"tiles": {"href": f"https://photos.example/{number}/tiled/{{TileCol}}_{{TileRow}}.jpg"}},
    }


def test_what_is_kept_of_a_photo():
    p = _photo(feature())
    assert (p["round"], p["wide"], p["turn"], p["lean"], p["day"], p["by"]) == (True, 360, 77, [3.2, 0.0], "2026-03-27", "somebody")
    assert p["licence"] == "CC BY-SA 4.0" and p["tiles"] == [8, 4, 720, 720] and p["at"] == [50.1109, 8.6821]
    flat = _photo(feature(around=False))
    assert not flat["round"] and flat["wide"] == 92 and "tiles" not in flat and "tiles" not in flat["from"]
    assert _photo(feature(**{"pers:interior_orientation": None}))["wide"] == 68
    assert _photo(feature(**{"view:azimuth": None})) is None  # it does not say where it looks to
    assert _photo(feature("../../etc/passwd")) is None and _photo({"id": ONE}) is None
    assert _photo(feature() | {"assets": {}}) is None


class NoCity:
    """Streets as the test wants them, in the units of the square."""

    def __init__(self, *streets: list[int]) -> None:
        self.streets = streets

    def made(self, name, x, y, make) -> bytes:
        return json.dumps(self.streets).encode()


@pytest.fixture
def street(tmp_path, monkeypatch):
    monkeypatch.setattr("reachpilot.street.is_public", lambda url: "router" not in url)
    monkeypatch.setattr("reachpilot.street.time.sleep", lambda s: None)
    return Street(httpx.Client(), tmp_path / "street", NoCity())


@respx.mock
def test_a_corner_is_asked_for_once_and_covers_its_neighbours(street):
    asked = respx.get(url__startswith=API).mock(
        return_value=httpx.Response(200, json={"features": [feature(), feature(TWO, around=False), {"id": "x"}]})
    )
    x, y = cell_at(HERE)
    assert [p["id"] for p in street.photos(x, y)] == [ONE, TWO] == [p["id"] for p in street.photos(x, y)] and asked.call_count == 1
    west, south, east, north = (float(v) for v in asked.calls[0].request.url.params["bbox"].split(","))
    assert west < HERE[1] < east and south < HERE[0] < north
    metres = (east - west) * 111320 * math.cos(math.radians(HERE[0]))
    assert 340 < metres < 400  # the corner itself is 196 metres wide


@respx.mock
def test_a_service_that_does_not_answer_is_asked_again(street):
    respx.get(url__startswith=API).mock(side_effect=[httpx.Response(429), httpx.Response(200, json={"features": [feature()]})])
    with pytest.raises(httpx.HTTPStatusError):
        street.photos(1, 2)
    assert len(street.photos(1, 2)) == 1


@respx.mock
def test_only_pictures_from_the_list_are_fetched(street):
    lost = feature(TWO)
    lost["assets"]["sd"]["href"] = "https://router.local/admin.jpg"
    bare = feature(THREE)
    bare["assets"]["sd"]["href"] = "http://photos.example/plain.jpg"
    respx.get(url__startswith=API).mock(return_value=httpx.Response(200, json={"features": [feature(), lost, bare]}))
    small = respx.get(f"https://photos.example/{ONE}/sd.jpg").mock(
        return_value=httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"})
    )
    tile = respx.get(f"https://photos.example/{ONE}/tiled/7_3.jpg").mock(
        return_value=httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})
    )
    assert street.picture(1, 2, ONE, "small") == (b"jpg", "image/jpeg") and small.called
    for number, part, error in (
        ("nobody", "small", KeyError),
        (ONE, "8_0", KeyError),
        (ONE, "0_4", KeyError),
        (ONE, "a_b", ValueError),
        (ONE, "7_3", ValueError),  # no picture
        (TWO, "small", ValueError),  # inside the network at home
        (THREE, "small", ValueError),  # not encrypted
    ):
        with pytest.raises(error):
            street.picture(1, 2, number, part)
    assert tile.called


def ride(kmh: float = 36, many: int = 12, number: int = 77, bend: int = 99, **more) -> list[dict]:
    """A ride to the north past the place, one photo every second. After 'bend' photos it turns to the east."""
    step, out, lat, lon = kmh / 3.6 / 111195, [], HERE[0] - many * kmh / 3.6 / 111195 / 2, HERE[1]
    for i in range(many):
        lat, lon = (lat + step, lon) if i < bend else (lat, lon + step / math.cos(math.radians(HERE[0])))
        p = {"id": str(1000 + i), "lat": f"{lat:.7f}", "lng": f"{lon:.7f}", "sequenceId": str(number), "sequenceIndex": str(i), "heading": "200"}
        p |= {"shotDate": f"2025-06-01 12:00:{i:02}.000", "visibility": "public", "autoImgProcessingStatus": "FINISHED", "projection": "PLANE"}
        out.append(p | {"imageLthUrl": f"https://photos.example/{i}/lth.jpg", "imageProcUrl": f"https://photos.example/{i}/proc.jpg"} | more)
    return out


def test_only_who_drives_or_cycles_looks_ahead():
    found = _ride(ride(), HERE)
    assert len(found) == 12 and {p["turn"] for p in found} == {0}  # as it moves, whatever the compass says
    one = found[0]
    assert (one["id"], one["round"], one["wide"], one["day"], one["ride"]) == ("k1000", False, 68, "2025-06-01", "k77")
    assert one["by"] == "© Grab and KartaView Contributors" and one["licence"] == "CC BY-SA 4.0" and "/77/0/" in one["seen"]
    assert _ride(ride(kmh=5), HERE) == [] == _ride([], HERE)  # on foot, and nothing at all
    assert _ride(ride(shotDate="unknown"), HERE) == []


@pytest.mark.parametrize("more", [{"visibility": "private"}, {"autoImgProcessingStatus": "NEW"}, {"projection": "SPHERE"}, {"imageLthUrl": None}])
def test_photos_without_blurred_faces_are_never_shown(more):
    assert _ride(ride(**more), HERE) == []


def test_in_a_bend_nobody_knows_where_the_camera_looked():
    found = _ride(ride(bend=6), HERE)
    assert {p["turn"] for p in found} == {0, 90} and len(found) == 11
    far = (HERE[0] + 0.02, HERE[1])
    assert _ride(ride(), far) == []  # a ride goes on for kilometres, only this corner counts


def test_a_traffic_light_is_one_photo():
    waiting = ride()
    for p in waiting[6:9]:
        p["lat"], p["lng"] = waiting[5]["lat"], waiting[5]["lng"]
    assert [p["id"] for p in _ride(waiting, HERE)] == [f"k{1000 + i}" for i in range(12) if i not in (6, 7, 8)]


@respx.mock
def test_the_newest_rides_past_a_corner(street):
    def answer(request):
        q = request.url.params
        if "sequenceId" in q:
            return httpx.Response(200, json={"result": {"data": ride(number=int(q["sequenceId"]))}})
        near = [{"sequenceId": str(n), "sequenceIndex": "160", "shotDate": f"20{10 + n}-01-01 10:00:00"} for n in range(1, 9)]
        return httpx.Response(200, json={"result": {"data": near}})

    asked = respx.get(url__startswith=RIDES).mock(side_effect=answer)
    jpg = httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"})
    small, large = (
        respx.get("https://photos.example/3/lth.jpg").mock(return_value=jpg),
        respx.get("https://photos.example/3/proc.jpg").mock(return_value=jpg),
    )
    x, y = cell_at(HERE)
    found = street.more(x, y)
    assert {p["ride"] for p in found} == {"k8", "k7", "k6", "k5", "k4"} and street.more(x, y) == found and asked.call_count == 6
    first = asked.calls[0].request.url.params
    assert first["radius"] == "190" and abs(float(first["lat"]) - HERE[0]) < 0.0012 and first["lat"] != f"{HERE[0]:.5f}"  # the corner, not the house
    assert all(c.request.url.params["page"] == "2" for c in asked.calls[1:])
    assert street.picture(x, y, "k1003", "small")[0] == street.picture(x, y, "k1003", "large")[0] == b"jpg" and small.called and large.called


def test_a_house_stands_on_the_street_and_not_on_the_footpath_behind_it():
    car, path = [1, 0, 100, 4096, 100], [0, 0, 70, 4096, 70]
    assert nearest_on([path, car], 500, 84, 60) == (500, 100)  # 16 to the street, 14 to the path
    assert nearest_on([path, car], 500, 72, 60) == (500, 70)
    assert nearest_on([car], 500, 300, 60) is None and nearest_on([], 1, 1, 60) is None


def test_where_one_stands_and_which_way_one_looks():
    tx, ty = tile_at(HERE)
    n, lat = 2**ZOOM, math.radians(HERE[0])
    x, y = ((HERE[1] + 180) / 360 * n - tx) * 4096, ((1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n - ty) * 4096
    metre = 4096 / (40075016.7 * math.cos(lat) / n)
    south = Street(httpx.Client(), Path("x"), NoCity([1, 0, y + 20 * metre, 4096, y + 20 * metre]))  # y runs to the south
    (at, turn) = south.front(HERE)
    assert turn == 0 and round((HERE[0] - at[0]) * 111000) == 20 and at[1] == pytest.approx(HERE[1], abs=1e-5)
    west = Street(httpx.Client(), Path("x"), NoCity([1, x - 12 * metre, 0, x - 12 * metre, 4096]))
    assert west.front(HERE)[1] == 90
    assert Street(httpx.Client(), Path("x"), NoCity([1, 0, 0, 10, 0])).front(HERE) is None


@respx.mock
def test_the_streets_come_from_the_map(tmp_path):
    respx.get(SOURCE).mock(return_value=httpx.Response(200, json={"tiles": ["https://tiles.example/{z}/{x}/{y}.pbf"]}))
    respx.get("https://tiles.example/14/5/6.pbf").mock(return_value=httpx.Response(200, content=TILE))
    lines = json.loads(Street(httpx.Client(), tmp_path, City(httpx.Client(), tmp_path / "city")).lines(5, 6))
    assert lines and all(line[0] in (0, 1) and len(line) >= 5 for line in lines)


def test_the_addresses_of_google():
    free = google(HERE, 77)
    assert free == "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=50.110900%2C8.682100&heading=77&pitch=0&fov=80"
    assert "heading" not in google(HERE, None)
    inside = google(HERE, 0, KEY, "en")
    assert inside.startswith(
        f"https://www.google.com/maps/embed/v1/streetview?key={KEY}&location=50.110900%2C8.682100&heading=0"
    ) and inside.endswith("language=en")


@pytest.fixture
def app(settings, street):
    services = make_services()
    services.street, services.city = street, street.city
    with TestClient(create_app(settings, services=services)) as c:
        with Session(c.app.state.engine) as db:
            p = TargetProfile(mode="inquiry", offer_summary="x", industries=["Café"], regions=["Frankfurt am Main"])
            camp = Campaign(mode="inquiry", description="Café in Frankfurt", profile_json=p.model_dump_json(), status="ready")
            db.add(camp)
            db.commit()
            place = {"lat": HERE[0], "lon": HERE[1], "km": 0.4, "deg": 10, "from": "Frankfurt am Main"}
            for name, raw in (("Café Muster", {"_place": place}), ("Café Ohne Ort", {})):
                db.add(
                    Organisation(campaign_id=camp.id, name=name, city="Frankfurt", source="openstreetmap", dedupe_key=name, raw_json=json.dumps(raw))
                )
            db.commit()
            c.search = f"/campaigns/{camp.id}"
        yield c


def test_from_a_match_down_to_the_street(app):
    page = app.get(app.search).text
    assert page.count(f"{app.search}/street?at=1") == 1 and f"{app.search}/street?at=2" not in page
    assert f"{app.search}/street?at=1" in app.get("/orgs/1").text and "/street?at=" not in app.get("/orgs/2").text
    assert f'data-street="{app.search}/street?at="' in app.get(f"{app.search}/city").text
    r = app.get(f"{app.search}/street?at=1")
    told = json.loads(re.search(r'id="street-data">(.*?)</script>', r.text, re.S)[1])
    assert told["at"] == 1 and told["key"] is False and [m["name"] for m in told["matches"]] == ["Café Muster"]
    assert "<iframe" not in r.text and "frame-src" not in r.headers["content-security-policy"]
    assert "Vor der Tür" in r.text and app.get("/campaigns/99/street").status_code == 404


@respx.mock
def test_the_page_gets_its_photos_from_this_computer(app):
    respx.get(url__startswith=API).mock(side_effect=[httpx.Response(200, json={"features": [feature()]}), httpx.Response(503)])
    respx.get(f"https://photos.example/{ONE}/sd.jpg").mock(return_value=httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"}))
    x, y = cell_at(HERE)
    found = app.get(f"/api/street/{x}/{y}").json()
    assert found[0]["id"] == ONE and "from" not in found[0] and "photos.example" not in json.dumps(found)
    picture = app.get(f"/api/street/{x}/{y}/{ONE}/small")
    assert picture.content == b"jpg" and picture.headers["content-type"] == "image/jpeg" and "max-age" in picture.headers["cache-control"]
    assert app.get(f"/api/street/{x}/{y}/{TWO}/small").status_code == 404
    assert app.get(f"/api/street/{x + 1}/{y}").status_code == 502 and app.get(f"/api/street/{CELL}/1").status_code == 404
    here = app.get(f"/api/street/at/{HERE[0]}/{HERE[1]}").json()
    assert here["cell"] == [x, y] and here["turn"] is None and here["frame"] == "" and "map_action=pano" in here["open"]
    assert app.get("/api/street/at/95/8").status_code == 404 and app.get("/api/street/lines/1/1").json() == []
    respx.get(url__startswith=RIDES).mock(side_effect=[httpx.Response(200, json={"result": {"data": []}}), httpx.Response(500)])
    assert app.get(f"/api/street/more/{x}/{y}").json() == [] and app.get(f"/api/street/more/{x + 1}/{y}").status_code == 502


def test_a_key_of_the_own_google_account_opens_the_window_on_this_page_only(app):
    assert app.post("/settings/street", data={"key": "<script>"}, follow_redirects=False).headers["location"] == "/settings?saved=no-key#streets"
    assert "sieht nicht wie ein Schlüssel" in app.get("/settings?saved=no-key").text
    assert app.post("/settings/street", data={"key": f"  {KEY} "}, follow_redirects=False).headers["location"] == "/settings?saved=street#streets"
    with Session(app.app.state.engine) as db:
        assert google_key(db) == KEY
    page = app.get(f"{app.search}/street")
    assert "<iframe" in page.text and page.headers["content-security-policy"].endswith("; frame-src https://www.google.com") and KEY not in page.text
    assert "frame-src" not in app.get(app.search).headers["content-security-policy"]
    assert KEY in app.get(f"/api/street/at/{HERE[0]}/{HERE[1]}").json()["frame"]
    app.post("/settings/street", data={"key": ""})
    assert "<iframe" not in app.get(f"{app.search}/street").text


def test_the_demo_has_no_photos_and_no_dead_buttons(tmp_path):
    with TestClient(create_app(Settings(_env_file=None, db_url="sqlite://", demo=True, data_dir=str(tmp_path), fetch_delay_s=0))) as c:
        page = c.post("/campaigns", data={"concept": "venue", "description": "Ich suche ein Restaurant in Frankfurt für 40 Personen."})
        c.post(f"{page.url}/start", data={"offer_summary": "Feier", "industries": "Restaurant", "regions": "Frankfurt am Main"})
        search = page.url.path
        assert "/street?at=" not in c.get(search).text and "/street?at=" not in c.get(f"{search}/city").text
        assert c.get(f"{search}/street").status_code == 404 and c.get("/api/street/1/1").status_code == 404


def lean(*how) -> list[float]:
    """What the page finds out about a painted photo, see fixtures/painted_street.js."""
    here = Path(__file__).parent
    worker = here.parent / "reachpilot" / "static" / "street-worker.js"
    out = subprocess.run(["node", here / "fixtures" / "painted_street.js", worker, *map(str, how)], capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout or json.dumps(out.stderr))


@pytest.mark.skipif(not shutil.which("node"), reason="without node")
@pytest.mark.parametrize("tilt,roll", [(0, 0), (-10, 4), (8, -2), (3, 12)])
def test_a_leaning_camera_is_noticed_by_the_walls(tilt, roll):
    *found, sure = lean(tilt, roll)
    assert found == pytest.approx([tilt, roll], abs=0.7) and sure == 1


@pytest.mark.skipif(not shutil.which("node"), reason="without node")
def test_where_nothing_stands_upright_the_picture_stays_as_it_is():
    assert lean(0, 0, "wood")[2] == 0


@pytest.mark.skipif(not shutil.which("node"), reason="without node")
def test_a_shaken_photo_is_noticed():
    sharp, shaken = lean(0, 0, "flat"), lean(0, 0, "shaken")
    assert sharp[0] > 0.7 and shaken[0] < 0.5
