"""Every named place around a town within a second, from the same map tiles that draw it.

The public server for questions about OpenStreetMap (Overpass) knows every detail, but on many days it takes a minute or gives up. The tiles
are plain files on a fast server: each covers 1.6 km and names shops, offices, restaurants, practices and much else. Website and address are
missing there; osm.py looks them up by number. Trades (craft=...) and a few other kinds are not in the tiles at all, see HELD."""

import math
import re
from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache

from reachpilot.city import ZOOM, City
from reachpilot.geo import Point, km_between

AT_ONCE = 48  # squares loaded side by side
HELD: dict[str, set[str]] = {  # what the tiles contain: https://github.com/openmaptiles/openmaptiles/blob/master/layers/poi/mapping.yaml
    "amenity": set(
        """arts_centre bank bar biergarten cafe cinema clinic college community_centre courthouse dentist doctors fast_food ferry_terminal
        fire_station food_court fuel hospital ice_cream kindergarten library marketplace nightclub nursing_home pharmacy place_of_worship
        police post_office prison pub restaurant school theatre townhall university veterinary""".split()
    ),
    "office": set(
        """accountant advertising_agency architect association charity company construction_company consulting cooperative courier coworking
        diplomatic educational_institution employment_agency energy_supplier engineer estate_agent financial financial_advisor forestry
        foundation geodesist government graphic_design guide insurance it lawyer logistics marketing moving_company newspaper ngo notary
        physician political_party private_investigator property_management publisher religion research security surveyor tax_advisor taxi
        telecommunication therapist translator travel_agent tutoring union university water_utility web_design""".split()
    ),
    "shop": set(
        """alcohol antiques art bag bakery beauty bed beverages bicycle books boutique butcher camera car car_repair car_parts carpet charity
        chemist chocolate clothes coffee computer confectionery convenience copyshop cosmetics deli department_store doityourself
        dry_cleaning electronics erotic fabric florist frozen_food furniture garden_centre general gift greengrocer hairdresser hardware
        hearing_aids hifi ice_cream interior_decoration jewelry kiosk laundry locksmith mall massage mobile_phone motorcycle music
        musical_instrument newsagent optician outdoor paint perfumery pet photo second_hand shoes sports stationery supermarket tailor
        tattoo ticket tobacco toys travel_agency video video_games watches weapons wholesale wine""".split()
    ),
    "tourism": set(
        """alpine_hut aquarium attraction camp_site caravan_site chalet gallery guest_house hostel hotel motel museum theme_park zoo""".split()
    ),
    "leisure": set("escape_game golf_course ice_rink hackerspace marina miniature_golf park sports_centre stadium swimming_area water_park".split()),
    "building": {"dormitory"},
    "sport": set(
        """boxing canoe chess climbing climbing_adventure cycling equestrian golf gymnastics karting rowing sailing scuba_diving shooting
        soccer swimming tennis yoga""".split()
    ),
}
_PUBLIC = {"government", "educational_institution", "ngo", "association", "union", "political_party", "university", "foundation", "religion"}
GROUPS = {  # where a name says enough, see NAMED in kinds.py
    "office": HELD["office"] - _PUBLIC - {"diplomatic", "research"},
    "shop": HELD["shop"],
    "sport": HELD["sport"] | {"sports_centre", "multi"},
    "health": {"doctors", "clinic"},
    "food": {"restaurant", "cafe", "fast_food", "bar", "pub", "biergarten", "ice_cream", "food_court", "bakery"},
    "public": _PUBLIC,
    "mosque": {"muslim"},
    "synagogue": {"jewish"},
    "hall": {"community_centre", "townhall", "public_building", "arts_centre", "hotel", "events_venue"},
}
_CONDITION = re.compile(r'\["([\w:]+)"(?:(=|~)"([^"]*)"(,i)?)?\]')
_VALUES = re.compile(r"(?:\(\^\|;\) \?|\^)?\(?([\w|]+)\)?(?: \?\(;\|\$\)|\$)?")  # 'a|b', '^(a|b)$' or one of several: '(^|;) ?(a|b) ?(;|$)'

_SORTS = {"n": "node", "w": "way", "r": "relation"}
Test = Callable[[str, str, str], bool]


@lru_cache(maxsize=2000)
def conditions(rule: str) -> tuple[tuple[str, str, str, bool], ...]:
    """'["office"="company"]["name"~"elektro",i]' -> (("office", "=", "company", False), ("name", "~", "elektro", True))"""
    return tuple((m[1], m[2] or "", m[3] or "", bool(m[4])) for m in _CONDITION.finditer(rule))


@lru_cache(maxsize=2000)
def held(rule: str, whole: bool = True) -> bool:
    """Whether the tiles alone can answer this rule completely, or at least in part."""
    kinds = 0
    for key, how, value, _ in conditions(rule):
        if key == "name":
            continue
        if key not in HELD:
            return False
        kinds += 1
        wanted = _VALUES.fullmatch(value)
        if how and not (wanted and (set(wanted[1].split("|")) <= HELD[key] if whole else set(wanted[1].split("|")) & HELD[key])):
            return False
    return kinds == 1  # a second key, such as the sport of a sports centre, is not in the tiles


def filter_of(rules: Iterable[str], named: Iterable[tuple[str, str]] = ()) -> Test:
    """One question for all rules: is a place with this class, kind and name what they ask for?"""
    ready = []
    for groups, name in named:
        for group in groups.split():
            ready.append((GROUPS[group], group in ("office", "public"), [re.compile(name, re.I)]))
    for rule in rules:
        kinds: set[str] | None = None
        office, names = False, []
        for key, how, value, any_case in conditions(rule):
            if key == "name":
                names.append(re.compile(value, re.I if any_case else 0))
            else:
                office = key == "office"
                kinds = set(_VALUES.fullmatch(value)[1].split("|")) if how else HELD[key]
        ready.append((kinds or set(), office, names))

    def fits(sort: str, kind: str, name: str) -> bool:
        kind = {kind, sort} if sort == "place_of_worship" else {kind}  # of a church the tiles name the religion
        return any(kind & kinds and (sort == "office") == office and all(n.search(name) for n in names) for kinds, office, names in ready)

    return fits


def key_of(sort: str, kind: str) -> str:
    if sort == "office":
        return "office"
    return next((k for k, kinds in HELD.items() if kind in kinds and k != "office"), "amenity")


def _corner(x: float, y: float) -> Point:
    n = 2**ZOOM
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n)))), x / n * 360 - 180


def squares(centre: Point, km: float) -> list[tuple[float, int, int]]:
    """All squares within the distance, the closest first, each with the distance of its nearest edge."""
    n = 2**ZOOM
    lat = math.radians(centre[0])
    cx, cy = (centre[1] + 180) / 360 * n, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n
    side = 40075.016 * math.cos(lat) / n
    reach = int(km / side) + 1
    out = []
    for x in range(int(cx) - reach, int(cx) + reach + 1):
        for y in range(int(cy) - reach, int(cy) + reach + 1):
            dx, dy = max(x - cx, cx - x - 1, 0), max(y - cy, cy - y - 1, 0)
            if (far := math.hypot(dx, dy) * side) <= km:
                out.append((far, x, y))
    return sorted(out)


def rings(city: City, centre: Point, km: float, fits: Test) -> Iterator[tuple[list[dict], float]]:
    """Places that fit, in the form Overpass answers in, the closest first. After every ring of squares: all so far, and up to which distance
    nothing is missing any more. Whoever has enough or no more time simply stops asking."""
    found: dict[str, dict] = {}
    todo = squares(centre, km)
    for i in range(0, len(todo), AT_ONCE):
        for x, y, places in city.places([(x, y) for _, x, y in todo[i : i + AT_ONCE]]):
            for number, sort, kind, name, px, py in places:
                if number in found or not fits(sort, kind, name):
                    continue
                lat, lon = _corner(x + px / 4096, y + py / 4096)
                if (far := km_between(*centre, lat, lon)) <= km:
                    tags = {"name": name, key_of(sort, kind): kind}
                    found[number] = {"type": _SORTS[number[0]], "id": int(number[1:]), "lat": lat, "lon": lon, "tags": tags, "km": far}
        yield sorted(found.values(), key=lambda e: e["km"]), todo[i + AT_ONCE][0] if i + AT_ONCE < len(todo) else km
