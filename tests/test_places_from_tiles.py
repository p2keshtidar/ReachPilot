"""Places from the map tiles: every shop and office around a town within a second, however busy the map server is."""

import json
import threading

import httpx

from reachpilot.city import City, places, tile_at
from reachpilot.profile import TargetProfile
from reachpilot.sources.kinds import INDUSTRY_NAMES, NAMED, of_kind, osm_filters
from reachpilot.sources.osm import OSMSource
from reachpilot.sources.tiles import filter_of, held, rings, squares
from tests.test_city import layer, part, pen, varint

MAINZ = (49.9929, 8.2473)


def named(number: int, kind: str, sub: str, name: str, x: int = 2000, y: int = 2000) -> bytes:
    """A layer with one place. The number carries the kind of object in its last digit: 1 = node, 2 = way."""
    raw = layer("poi", 1, pen([(x, y)], close=False), **{"class": kind, "subclass": sub, "name": name})
    return raw.replace(part(2, b""), b"") if number < 0 else with_number(raw, number)


def with_number(tile: bytes, number: int) -> bytes:
    """Puts the number in front of the only feature of a tile."""
    size, at = 0, 1
    inner = tile[1:]
    while inner[at - 1] >= 0x80:
        at += 1
    body = inner[at:]
    name_end = 2 + body[1]  # the name of the layer comes first
    assert body[name_end] == 0x12, size
    cut = name_end + 1
    length, shift = 0, 0
    while True:
        byte = body[cut]
        length |= (byte & 0x7F) << shift
        cut, shift = cut + 1, shift + 7
        if byte < 0x80:
            break
    feature = part(1, number) + body[cut : cut + length]
    return part(3, body[:name_end] + part(2, feature) + body[cut + length :])


def test_the_names_are_read_from_a_square():
    tile = named(1231, "dentist", "dentist", "Zahnarztpraxis Muster") + named(1242, "office", "company", "Muster Elektrotechnik")
    tile += named(1251, "bus", "bus_stop", "Marktplatz") + named(1261, "shop", "bakery", "")
    assert [p[:4] for p in places(tile)] == [
        ["n123", "dentist", "dentist", "Zahnarztpraxis Muster"],
        ["w124", "office", "company", "Muster Elektrotechnik"],
    ]
    assert places(b"") == [] and places(layer("building", 3, pen([(0, 0), (9, 0), (9, 9)]), render_height=9)) == []


def test_what_the_tiles_can_answer():
    assert held('["amenity"="dentist"]') and held('["shop"~"laundry|dry_cleaning"]') and held('["office"]["name"~"verlag",i]')
    assert not held('["craft"="electrician"]') and not held('["leisure"="sports_centre"]["sport"="swimming"]')
    assert not held('["shop"~"deli|cheese"]') and held('["shop"~"deli|cheese"]', whole=False)


def fits(kind: str, sort: str, sub: str, name: str) -> bool:
    rules = [r for r in osm_filters([kind], []) if held(r, whole=False)]
    return filter_of(rules, of_kind([kind], NAMED))(sort, sub, name)


def test_the_name_decides_only_where_it_is_clear():
    assert fits("Reinigung", "office", "company", "Muster Gebäudereinigung GmbH")
    assert not fits("Reinigung", "office", "association", "Kassenärztliche Vereinigung")
    assert fits("Werbeagentur", "office", "company", "Muster Werbetechnik")
    assert not any(fits("Werbeagentur", "office", "government", n) for n in ("Agentur für Arbeit", "Gewerbeaufsicht", "Stelle für Asylbewerber"))
    assert fits("Bauunternehmen", "office", "company", "Muster Hoch- und Tiefbau")
    assert not fits("Bauunternehmen", "office", "company", "Orgelbau Muster")
    assert fits("Pizzeria", "restaurant", "restaurant", "Pizzeria Sole") and not fits("Pizzeria", "restaurant", "restaurant", "Gasthof Krone")
    assert not fits("Grafikdesigner", "shop", "furniture", "Design Möbel")
    assert fits("Moscheen", "place_of_worship", "muslim", "Moschee") and not fits("Moscheen", "place_of_worship", "christian", "Dom")


def test_words_people_use_lead_to_a_kind():
    for word in ("Kindergärten", "Metzgerei", "Fleischereien", "Winzer", "Gasthof", "Kneipen", "Logopädin", "Tankstelle", "Bioläden", "Grundschulen"):
        assert osm_filters([word], []) != osm_filters([f"X{word}x"], []), word
    assert len(INDUSTRY_NAMES) == len(set(INDUSTRY_NAMES)) > 200


def test_squares_start_in_the_middle():
    near = squares(MAINZ, 5)
    assert near[0][0] == 0 and [d for d, *_ in near] == sorted(d for d, *_ in near) and 30 < len(near) < 80
    assert near[0][1:] == tile_at(MAINZ)


class Town:
    """One square with places, the others are empty."""

    def __init__(self, found: list[list]) -> None:
        self.found, self.asked = found, 0

    def places(self, wanted):
        for i, (x, y) in enumerate(wanted):
            self.asked += 1
            yield x, y, self.found if i == 0 and self.asked == 1 else []


DENTISTS = [["n1", "dentist", "dentist", "Praxis Eins", 100, 100], ["w2", "dentist", "dentist", "Praxis Zwei", 3000, 3000]]
DENTISTS += [["n3", "shop", "bakery", "Bäckerei", 5, 5]]


def test_ring_by_ring():
    found = list(rings(Town(DENTISTS), MAINZ, 12, filter_of(osm_filters(["Zahnarzt"], [])[:1])))
    places_, sure = found[-1]
    assert {e["tags"]["name"] for e in places_} == {"Praxis Eins", "Praxis Zwei"} and sure == 12 and found[0][1] < 12
    assert places_[0]["type"] in ("node", "way") and places_[0]["tags"]["amenity"] == "dentist" and places_[0]["km"] < 3


def source(tmp_path, overpass, town=None, calls=None):
    """An address search that knows the details of node 1, and a map server that answers as told."""

    def answer(request):
        path = request.url.path
        if calls is not None:
            calls.append((path, dict(request.url.params)))
        if path == "/search" and request.url.params["q"] == "Mainz":
            return httpx.Response(200, json=[{"lat": str(MAINZ[0]), "lon": str(MAINZ[1])}])
        if path == "/lookup":
            told = {"osm_type": "node", "osm_id": 1, "name": "Praxis Eins", "extratags": {"website": "https://eins.example", "phone": "06131 1"}}
            return httpx.Response(200, json=[told | {"address": {"road": "Weg", "house_number": "1", "postcode": "55116", "city": "Mainz"}}])
        return overpass(request) if path == "/api/interpreter" else httpx.Response(200, json=[])

    made = OSMSource(httpx.Client(transport=httpx.MockTransport(answer)), "t", tmp_path, town or Town(DENTISTS))
    made.gap_s, made.pauses = 0.0, ()
    return made


SEARCH = TargetProfile(mode="inquiry", offer_summary="x", industries=["Zahnarzt"], regions=["Mainz"], radius_km=5)


def test_a_busy_server_stops_nobody(tmp_path):
    never, calls = threading.Event(), []
    busy = source(tmp_path, lambda r: never.wait(20) and httpx.Response(200, json={"elements": []}) or httpx.Response(504), calls=calls)
    found = busy.search_quick(SEARCH, 50, patience=0.4)
    never.set()
    first = next(c for c in found if c.name == "Praxis Eins")
    assert {c.name for c in found} == {"Praxis Eins", "Praxis Zwei"} and not any(c.raw.get("_partial") for c in found)
    assert (first.website, first.phone, first.city, first.match) == ("https://eins.example", "06131 1", "Mainz", "exact")
    assert first.source_url == "https://www.openstreetmap.org/node/1"
    assert [p["osm_ids"] for path, p in calls if path == "/lookup"] in (["N1,W2"], ["W2,N1"])


def test_details_are_asked_for_once(tmp_path):
    calls = []
    for _ in range(2):
        source(tmp_path, lambda r: httpx.Response(504), calls=calls).search_quick(SEARCH, 50, patience=0.3)
    assert sum(path == "/lookup" for path, _ in calls) == 1


def test_the_full_answer_wins_and_names_add_to_it(tmp_path):
    whole = [{"type": "node", "id": 1, "lat": MAINZ[0], "lon": MAINZ[1], "tags": {"name": "Praxis Eins", "website": "https://full.example"}}]
    found = source(tmp_path, lambda r: httpx.Response(200, json={"elements": whole})).search_quick(SEARCH, 50)
    assert {c.name: c.website for c in found} == {"Praxis Eins": "https://full.example", "Praxis Zwei": None}


def test_counting_needs_no_server(tmp_path):
    one = SEARCH.model_copy(update={"industries": ["Bäckerei"]})
    calls = []
    assert source(tmp_path, lambda r: httpx.Response(504), calls=calls).count(SEARCH.model_copy(update={"industries": ["Apotheke"]})) == 0
    assert one.industries and not any(path == "/api/interpreter" for path, _ in calls)


def test_more_than_forty_are_asked_for_in_quarters(tmp_path):
    boxes = []

    def answer(request):
        q = request.url.params
        if q.get("q") == "Mainz":
            return httpx.Response(200, json=[{"lat": str(MAINZ[0]), "lon": str(MAINZ[1])}])
        boxes.append(q["viewbox"])
        many = 40 if len(boxes) == 1 else 3
        hit = lambda i: {"osm_type": "node", "osm_id": len(boxes) * 100 + i, "lat": MAINZ[0], "lon": MAINZ[1], "name": f"E{len(boxes)}-{i}"}  # noqa: E731
        return httpx.Response(200, json=[hit(i) for i in range(many)])

    s = OSMSource(httpx.Client(transport=httpx.MockTransport(answer)), "t", tmp_path)
    s.gap_s = 0.0
    p = SEARCH.model_copy(update={"industries": ["Elektriker"]})
    found = s._selection("Mainz", p, ['["craft"="electrician"]'])
    assert len(found) == 52 and len(boxes) == 5 and len(set(boxes)) == 5 and all(c.raw["_partial"] for c in found)


def test_a_square_is_kept_as_a_short_list(tmp_path):
    asked = []

    def answer(request):
        asked.append(request.url.path)
        if request.url.path == "/planet":
            return httpx.Response(200, json={"tiles": ["https://tiles.example/{z}/{x}/{y}"]})
        return httpx.Response(200, content=named(1231, "dentist", "dentist", "Praxis")) if "/8567/" in request.url.path else httpx.Response(500)

    city = City(httpx.Client(transport=httpx.MockTransport(answer)), tmp_path)
    for _ in range(2):
        assert [(x, len(found)) for x, _, found in city.places([(8567, 5570), (8568, 5570)])] == [(8567, 1), (8568, 0)]
    kept = json.loads((tmp_path / "places" / "8567-5570.json").read_text(encoding="utf-8"))
    assert kept == [["n123", "dentist", "dentist", "Praxis", 2000, 2000]] and sum("/8567/" in a for a in asked) == 1
    assert varint(300) == b"\xac\x02"
