"""The places of OpenStreetMap in a file on this computer. No public server is asked, so it may be used for customers, and every trade is in it.

The public servers are meant for small searches of one's own: Overpass forbids commercial apps, and Nominatim forbids fetching all places of an
area. The data themselves are free for any use with attribution (ODbL). scripts/build_places.py makes the file from an extract."""

import json
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from reachpilot.geo import Point, at_town, km_between
from reachpilot.profile import TargetProfile
from reachpilot.sources.arbeitnow import town_of
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import NAMED, of_kind, osm_filters
from reachpilot.sources.osm import OSMSource
from reachpilot.sources.tiles import conditions, filter_of

KEYS = ("amenity", "shop", "office", "craft", "tourism", "leisure", "healthcare", "club", "sport", "industrial", "man_made", "social_facility")
KEYS += ("building", "wholesale", "landuse")
TABLES = """CREATE TABLE IF NOT EXISTS place (id INTEGER PRIMARY KEY, kind TEXT, number INTEGER, lat REAL, lon REAL, sorts TEXT, tags TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS spot USING rtree(id, south, north, west, east);
CREATE TABLE IF NOT EXISTS town (name TEXT COLLATE NOCASE, lat REAL, lon REAL, people INTEGER);
CREATE INDEX IF NOT EXISTS town_name ON town (name);
CREATE TABLE IF NOT EXISTS about (key TEXT PRIMARY KEY, value TEXT);"""


def worth_keeping(tags: dict[str, str]) -> bool:
    """Named places of a kind the app can look for. Most houses and fields have a kind but no name."""
    return bool(tags.get("name")) and (any(k in tags for k in KEYS) or "healthcare:speciality" in tags)


def write(file: Path, places: Iterable[tuple[str, int, float, float, dict]], towns: Iterable[tuple[str, float, float, int]], day: str = "") -> int:
    """places: kind (node, way, relation), number, position, tags. The file appears only when it is complete."""
    part = file.with_suffix(".part")
    part.unlink(missing_ok=True)
    file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(part)) as db, db:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + TABLES)
        many = 0
        for many, (kind, number, lat, lon, tags) in enumerate(places, 1):  # noqa: B007
            sorts = " ".join(f"{k}={v}" for k, v in tags.items() if k in KEYS or k == "healthcare:speciality")
            row = (many, kind, number, lat, lon, sorts, json.dumps(tags, ensure_ascii=False, separators=(",", ":")))
            db.execute("INSERT INTO place VALUES (?, ?, ?, ?, ?, ?, ?)", row)
            db.execute("INSERT INTO spot VALUES (?, ?, ?, ?, ?)", (many, lat, lat, lon, lon))
        db.executemany("INSERT INTO town VALUES (?, ?, ?, ?)", towns)
        db.execute("INSERT INTO about VALUES ('day', ?)", (day,))
    part.replace(file)
    return many


@lru_cache(maxsize=2000)
def _tests(rule: str) -> tuple:
    return tuple((key, how, re.compile(value, re.I if any_case else 0) if how == "~" else value) for key, how, value, any_case in conditions(rule))


def matches(rule: str, tags: dict[str, str]) -> bool:
    """The same questions the map server understands: ["shop"="bakery"], ["craft"~"^(tiler|floorer)$"], ["name"~"dach",i]."""
    tests = _tests(rule)
    return bool(tests) and all(k in tags and (not how or (tags[k] == v if how == "=" else v.search(tags[k]))) for k, how, v in tests)


class OwnMap(OSMSource):
    """Asks the file instead of the servers. Everything else, such as the wider search, works as before."""

    def __init__(self, file: Path) -> None:
        self.file, self.cache, self.city = file, None, None

    def _ask(self, sql: str, values: tuple = ()) -> list[tuple]:
        with closing(sqlite3.connect(f"file:{self.file}?mode=ro", uri=True, timeout=10)) as db:
            return db.execute(sql, values).fetchall()

    @property
    def day(self) -> str:
        return next((v for (v,) in self._ask("SELECT value FROM about WHERE key = 'day'")), "")

    def _geocode(self, place: str) -> Point:
        point = town_of(place)
        if point is None:
            rows = self._ask("SELECT lat, lon FROM town WHERE name = ? ORDER BY people DESC LIMIT 1", (place.strip(),))
            point = rows[0] if rows else None
        if point is None:
            raise ValueError(f"Ort nicht gefunden: {place}")
        return point

    def is_town(self, name: str) -> bool:
        return self.position(name) is not None

    def _elements(self, region: str, profile: TargetProfile) -> tuple[float, float, list[dict]]:
        lat, lon = self._geocode(region)
        km = min(profile.radius_km, 50)
        north, east = km / 111, km / km_between(lat, lon, lat, lon + 1)
        rows = self._ask(
            "SELECT p.kind, p.number, p.lat, p.lon, p.tags FROM spot s JOIN place p ON p.id = s.id "
            "WHERE s.south >= ? AND s.north <= ? AND s.west >= ? AND s.east <= ?",
            (lat - north, lat + north, lon - east, lon + east),
        )
        rules, named = osm_filters(profile.industries, profile.keywords), of_kind(profile.industries, NAMED)
        by_name = filter_of([], named) if named else None
        out = []
        for kind, number, y, x, raw in rows:
            tags = json.loads(raw)
            if not any(matches(r, tags) for r in rules):
                sort = next(((k, tags[k]) for k in ("office", "amenity", "shop", "leisure", "tourism") if k in tags), None)
                if not by_name or not sort or not by_name(sort[0], sort[1], tags["name"]):
                    continue
            if km_between(lat, lon, y, x) <= km:
                out.append({"type": kind, "id": number, "lat": y, "lon": x, "tags": tags})
        return lat, lon, out

    def search_quick(self, profile: TargetProfile, limit: int, patience: float = 0) -> list[Candidate]:
        return self.search(profile, limit)

    def count(self, profile: TargetProfile) -> int:
        return len(self.search(profile, 5000))

    def locate(self, cand: Candidate) -> str:
        return ""


def position(place: str) -> Point | None:
    """Where a town lies, from the postal codes that come with the app."""
    return town_of(place) or at_town(place)
