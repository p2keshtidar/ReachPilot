"""Distance and direction between two places, and where a postal code lies. Good enough for a region, and no server is asked."""

import gzip
import math
import re
from functools import lru_cache
from pathlib import Path

from reachpilot.embed import fold

Point = tuple[float, float]


def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, math.radians(lat2 - lat1))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Direction as on a compass: 0 = north, 90 = east."""
    x = (lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return round(math.degrees(math.atan2(x, lat2 - lat1))) % 360


@lru_cache(maxsize=1)
def _codes() -> tuple[dict[tuple[str, str], tuple[float, float, str]], dict[str, list[Point]]]:
    """Postal codes and town names of Germany, Austria and Switzerland, see scripts/make_postcodes.py."""
    codes: dict[tuple[str, str], tuple[float, float, str]] = {}
    towns: dict[str, list[Point]] = {}
    text = gzip.decompress((Path(__file__).parent / "postcodes.txt.gz").read_bytes()).decode("utf-8")
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        country, code, lat, lon, names = line.split(";")
        point = (float(lat), float(lon))
        codes[country, code] = (*point, names.split("|")[0])
        for name in names.split("|"):
            towns.setdefault(fold(name), []).append(point)
    return codes, towns


def at_postcode(code: str, country: str = "DE") -> tuple[float, float, str] | None:
    """Position and name of the town. Open data often comes in capitals and without umlauts: 'KOLN' is 'Köln' here."""
    digits = re.sub(r"\D", "", code)
    return _codes()[0].get((country, digits.zfill(5) if country == "DE" and digits else digits))


def at_town(name: str) -> Point | None:
    """The middle of a town, if there is only one of that name. 'Neustadt' needs a real map."""
    places = _codes()[1].get(fold(name.strip()), [])
    if not places:
        return None
    lat, lon = sum(p[0] for p in places) / len(places), sum(p[1] for p in places) / len(places)
    return (lat, lon) if max(km_between(lat, lon, *p) for p in places) < 30 else None


def is_known_place(name: str) -> bool:
    """A name with a postal code of its own, however many places share it."""
    return bool(_codes()[1].get(fold(name.strip())))


def place_from(centre: Point, point: Point, region: str) -> dict:
    """What the radar needs: distance and direction from the searched town."""
    return {
        "km": round(km_between(*centre, *point), 1),
        "deg": bearing(*centre, *point),
        "from": region,
        "lat": point[0],
        "lon": point[1],
    }
