"""The places of OpenStreetMap in a file on this computer. No public server is asked, so it may be used for customers, and every trade is in it.

The public servers are meant for small searches of one's own: Overpass forbids commercial apps, and Nominatim forbids fetching all places of an
area. The data themselves are free for any use with attribution (ODbL). scripts/build_places.py makes the file from an extract."""

import json
import logging
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import httpx

from reachpilot.addresses import from_tags
from reachpilot.embed import fold
from reachpilot.geo import Point, at_postcode, at_town, km_between
from reachpilot.homepage import plain, split_name
from reachpilot.profile import TargetProfile
from reachpilot.sources.arbeitnow import town_of
from reachpilot.sources.base import Candidate
from reachpilot.sources.exact import EXACT, is_other, is_strict
from reachpilot.sources.kinds import NAMED, of_kind, osm_filters
from reachpilot.sources.osm import OSMSource
from reachpilot.sources.tiles import GROUPS, conditions
from reachpilot.web.site import registrable_domain

log = logging.getLogger(__name__)
STATES = set(
    """baden-wuerttemberg bayern berlin-brandenburg brandenburg hessen mecklenburg-vorpommern niedersachsen nordrhein-westfalen nrw rheinland-pfalz
    saarland sachsen sachsen-anhalt schleswig-holstein thueringen deutschland germany""".split()
)
KEYS = ("amenity", "shop", "office", "craft", "tourism", "leisure", "healthcare", "club", "sport", "industrial", "man_made", "social_facility")
KEYS += ("building", "wholesale", "landuse")
TABLES = """CREATE TABLE IF NOT EXISTS place (id INTEGER PRIMARY KEY, kind TEXT, number INTEGER, lat REAL, lon REAL, core TEXT, tags TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS spot USING rtree(id, south, north, west, east);
CREATE TABLE IF NOT EXISTS town (name TEXT COLLATE NOCASE, lat REAL, lon REAL, people INTEGER);
CREATE INDEX IF NOT EXISTS town_name ON town (name);
CREATE TABLE IF NOT EXISTS about (key TEXT PRIMARY KEY, value TEXT);"""


def core_of(name: str) -> str:
    """'Oertel & Beispiel GmbH' and 'Oertel&Beispiel' are the same company."""
    return re.sub(r"[ &]", "", split_name(name)[0])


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
            row = (many, kind, number, lat, lon, core_of(tags["name"]), json.dumps(tags, ensure_ascii=False, separators=(",", ":")))
            db.execute("INSERT INTO place VALUES (?, ?, ?, ?, ?, ?, ?)", row)
            db.execute("INSERT INTO spot VALUES (?, ?, ?, ?, ?)", (many, lat, lat, lon, lon))
        db.execute("CREATE INDEX place_core ON place (core)")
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


MOST_KM = 100  # a file answers that in a second or two, the public servers do not


def kinds_on_map(kind: str, tags: dict[str, str]) -> bool:
    """Whether the map files a place under this kind. What only its name suggests does not count here, nor what is merely possible."""
    exact = EXACT.get(fold(kind))
    return any(matches(rule, tags) for rule in (exact.sure if exact else osm_filters([kind], [])) if '"name"' not in rule)


def named_so(kind: str, tags: dict[str, str]) -> bool:
    """Whether the name of a place says that it is of this kind, and nothing speaks against it. Where others offer the same (~ in the table), the
    patterns are only a guess, a piano shop may move pianos: there the name has to say the word itself, as "Musterhaus" does."""
    exact = EXACT.get(fold(kind))
    if not exact or not tags.get("name") or is_other([kind], tags) or not (exact.alone or exact.called(fold(tags["name"]))):
        return False
    return any('"name"' in r and matches(r, tags) for r in exact.rules)


class Area:
    """All places around a point, sorted by their tags: a hundred questions about them take hardly longer than one."""

    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows  # kind, number, latitude, longitude
        self.tags: list[dict[str, str]] = [json.loads(row[4]) if isinstance(row[4], str) else row[4] for row in rows]
        self._sorted: dict[str, dict[str, list[int]]] = {}

    SORTS = ("office", "amenity", "shop", "leisure", "tourism")

    def _by(self, key: str) -> dict[str, list[int]]:
        """The places with this tag under each of its values. 'office=lawyer' and the like stand together under ''."""
        if key not in self._sorted:
            table = defaultdict(list)
            for i, tags in enumerate(self.tags):
                value = tags.get(key) if key else next((f"{k}={tags[k]}" for k in self.SORTS if k in tags), None)
                if value is not None:
                    table[value].append(i)
            self._sorted[key] = table
        return self._sorted[key]

    def _met(self, rule: str) -> set[int]:
        (key, how, value), *rest = _tests(rule) or [("", "=", "-")]
        first = (at for v, at in self._by(key).items() if not how or (v == value if how == "=" else value.search(v)))
        return {
            i
            for at in first
            for i in at
            if all(k in self.tags[i] and (not h or (self.tags[i][k] == v if h == "=" else v.search(self.tags[i][k]))) for k, h, v in rest)
        }

    def _named(self, industries: list[str]) -> set[int]:
        """Places whose tags say little, but whose name says it all."""
        out = set()
        for groups, pattern in of_kind(industries, NAMED):
            name = re.compile(pattern, re.I)
            for group in groups.split():
                for value, at in self._by("").items():
                    sort, _, kind = value.partition("=")
                    if kind in GROUPS[group] and (sort == "office") == (group in ("office", "public")):
                        out |= {i for i in at if name.search(self.tags[i]["name"])}
        return out

    def of(self, industries: list[str], keywords: list[str] = ()) -> set[int]:
        """The places of these kinds."""
        strict = [k for k in industries if is_strict(k)]  # a canoe club is no canoe rental
        others = [k for k in industries if k not in strict]
        out = {i for rule in (osm_filters(others, list(keywords)) if others or not strict else []) for i in self._met(rule)}
        for kind in strict:
            out |= {i for i in set().union(*map(self._met, osm_filters([kind], []))) if not is_other([kind], self.tags[i])}
        out |= {i for i in self._named(industries) - out if others or not is_other(strict, self.tags[i])}
        kinds = fold(" ".join(industries))
        if re.search(r"arzt|aerzt|praxis|loge\b", kinds) and not re.search(r"zahn|kiefer|oral|dent", kinds):
            out = {i for i in out if self.tags[i].get("amenity") != "dentist"}
        return out


def _same_town(a: str, b: str) -> bool:
    """'Frankfurt' and 'Frankfurt am Main' are one town, 'Bad Homburg' and 'Bad Soden' are two."""
    x, y = plain(a).split(), plain(b).split()
    n = 2 if x[:1] in (["bad"], ["sankt"], ["st"], ["markt"], ["neu"], ["alt"]) else 1
    return bool(x) and x[:n] == y[:n]


class OwnMap(OSMSource):
    patience = 1.5  # when many ask at once, the file knows nearly every town too
    KEEP_FILES = 3000  # only where towns lie, no places
    """Asks the file instead of the servers. Everything else, such as the wider search, works as before."""

    def __init__(self, file: Path, client: httpx.Client | None = None, user_agent: str = "", cache: Path | None = None) -> None:
        """client: only for searches of one's own, to ask the public server where a place lies and for the address of a single match."""
        super().__init__(client, user_agent, cache)
        self.file = file

    def _ask(self, sql: str, values: tuple = ()) -> list[tuple]:
        with closing(sqlite3.connect(f"file:{self.file}?mode=ro", uri=True, timeout=10)) as db:
            return db.execute(sql, values).fetchall()

    @property
    def day(self) -> str:
        return next((v for (v,) in self._ask("SELECT value FROM about WHERE key = 'day'")), "")

    def _geocode(self, place: str) -> Point:
        if self.client:  # knows streets, regions and every spelling
            try:
                return super()._geocode(place)
            except httpx.HTTPError as e:
                log.info("the file has to know the place: %s", type(e).__name__)
        if point := self._town(place):
            return point
        if fold(place.strip()) in STATES:
            raise ValueError(f"{place} ist zu groß für einen Umkreis. Nenne eine Stadt darin")
        raise ValueError(f"Ort nicht gefunden: {place}")

    def _biggest(self, name: str) -> tuple[float, float, int] | None:
        """The town with the most people whose name is this or starts with it: 'Limburg' is Limburg an der Lahn."""
        start = re.sub(r"([%_\\])", r"\\\1", name)
        sql = "SELECT lat, lon, people FROM town WHERE name = ? OR name LIKE ? ESCAPE '\\' ORDER BY people DESC LIMIT 1"
        return next(iter(self._ask(sql, (name, f"{start} %"))), None)

    def _town(self, place: str) -> Point | None:
        """'Frankfurt' is the big one, 'Halle' is Halle (Saale), 'Frankfurt-Höchst' is the district of that town and '60311' a postal code."""
        name = place.rsplit(",", 1)[-1].strip()
        if code := re.search(r"\b\d{5}\b", place):
            known = at_postcode(code[0])
            return known[:2] if known else None
        if len(name) < 2 or fold(name) in STATES:
            return None
        found = self._biggest(name)
        if found and (found[2] >= 1000 or at_town(name) is None):
            return found[:2]
        if point := town_of(name):  # Austria and Switzerland, 'Munich' and 'Muenchen'
            return point
        if found:
            return found[:2]
        first, *rest = re.split(r"[\s-]+", name, maxsplit=1)
        town = self._biggest(first) if rest and len(first) > 2 else None
        if town and town[2] >= 10_000:  # a district, or at least the town
            return self._district(town[:2], rest[0]) or town[:2]
        return None

    def is_town(self, name: str) -> bool:
        if self.client:
            return super().is_town(name)
        return self.position(name) is not None

    def is_district(self, town: str, name: str) -> bool:
        """'Neukölln' lies in Berlin, 'Notdienst' does not."""
        middle = self._town(town)
        return bool(middle and self._district(middle, name))

    def _district(self, middle: Point, name: str) -> Point | None:
        """The nearest one of this name: 'Nordend' is Nordend-West and not the one in the next town."""
        start = re.sub(r"([%_\\])", r"\\\1", name)
        near = self._ask("SELECT lat, lon FROM town WHERE name = ? OR name LIKE ? ESCAPE '\\'", (name, f"{start}-%"))
        return min((p for p in near if km_between(*middle, *p) < 25), key=lambda p: km_between(*middle, *p), default=None)

    def _elements(self, region: str, profile: TargetProfile) -> tuple[float, float, list[dict]]:
        lat, lon = self._geocode(region)
        area = Area(self._around(lat, lon, min(profile.radius_km, MOST_KM)))
        found = sorted(area.of(profile.industries, profile.keywords))
        return lat, lon, [dict(zip(("type", "id", "lat", "lon"), area.rows[i][:4], strict=True)) | {"tags": area.tags[i]} for i in found]

    def _around(self, lat: float, lon: float, km: float) -> list[tuple]:
        """In one piece: read row by row, 40,000 places hand the interpreter to somebody else 40,000 times, and with six people searching at the
        same time 0.2 seconds became more than nine."""
        north, east = km / 111, km / km_between(lat, lon, lat, lon + 1)
        ((raw,),) = self._ask(
            "SELECT json_group_array(json_array(p.kind, p.number, p.lat, p.lon, json(p.tags))) FROM spot s JOIN place p ON p.id = s.id "
            "WHERE s.south >= ? AND s.north <= ? AND s.west >= ? AND s.east <= ?",
            (lat - north, lat + north, lon - east, lon + east),
        )
        return [tuple(row) for row in json.loads(raw) if km_between(lat, lon, row[2], row[3]) <= km]

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        """The nearest ones, but whoever has on the map what was asked for comes along from anywhere in the area."""
        found = super().search(profile, 10**6)
        if len(found) <= limit or not profile.must_have:
            return found[:limit]
        from reachpilot.agent.fit import map_proof  # needs the profile, and the profile needs the names of the map

        return sorted(found, key=lambda c: (-map_proof(profile, c), c.distance_km or 0))[:limit]

    def search_quick(self, profile: TargetProfile, limit: int, patience: float = 0) -> list[Candidate]:
        return self.search(profile, limit)

    def count(self, profile: TargetProfile) -> int:
        return len(self.search(profile, 5000))

    def tally(self, profile: TargetProfile, kinds: list[str], wishes: list[str]) -> dict:
        """While somebody still fills in the form: how many places of every kind there are, how many of those that are looked for have on the map what
        could be asked for, and how many of them everything that is asked for. What the map cannot know is left out."""
        from reachpilot.agent.fit import proofs  # both need the names of the map
        from reachpilot.facts import knows, on_map

        rows = {row[:2]: row for region in profile.regions[:3] for row in self._around(*self._geocode(region), min(profile.radius_km, MOST_KM))}
        area, needs = Area(list(rows.values())), profile.must_have
        found = [area.tags[i] for i in area.of(profile.industries, profile.keywords)]
        return {
            "places": len(found),
            "proven": sum(proofs(needs, tags["name"], tags) == len(needs) for tags in found) if needs else None,
            "kinds": {k: len(area.of([k])) for k in kinds},
            "wishes": {w: sum(bool(on_map(w, tags)) for tags in found) for w in wishes if knows(w)},
        }

    def locate(self, cand: Candidate) -> str:
        return super().locate(cand) if self.client else ""

    def firm(self, name: str, town: str, code: str, near: Point) -> dict[str, str]:
        """Address, website and phone of a company that is known by its name. The name alone is never enough, there are many Müller GmbH: the town or
        the postal code has to fit. A single word has to be a company on the map too, because 'Fischer' can also be the bakery next door.
        Two branches with different addresses say nothing."""
        words, form = split_name(name)
        hits = []
        for kind, number, lat, lon, raw in self._ask("SELECT kind, number, lat, lon, tags FROM place WHERE core = ?", (core_of(name),)):
            tags, km = json.loads(raw), km_between(*near, lat, lon)
            here = code == tags.get("addr:postcode", "-") or _same_town(town, tags.get("addr:city", "")) or km <= 3
            sure = " " in words or (form and split_name(tags["name"])[1] == form) or ("office" in tags and "craft" not in tags)
            if km <= 25 and here and sure:
                hits.append((tags.get("addr:postcode") != code, km, f"https://www.openstreetmap.org/{kind}/{number}", tags))
        hits = [h for h in sorted(hits, key=lambda h: h[:3]) if h[0] == min(x[0] for x in hits)]

        def only(values: list[tuple[str, str]], same=lambda v: v) -> tuple[str, str]:
            values = [(v, page) for v, page in values if v]
            return values[0] if len({same(v) for v, _ in values}) == 1 else ("", "")

        address, page = only([(from_tags(t) if t.get("addr:postcode") and t.get("addr:city") else "", p) for *_, p, t in hits])
        more = {
            "website": only([(t.get("website") or t.get("contact:website") or "", p) for *_, p, t in hits], registrable_domain)[0],
            "phone": only([(t.get("phone") or t.get("contact:phone") or "", p) for *_, p, t in hits])[0],
            "email": only([(t.get("email") or t.get("contact:email") or "", p) for *_, p, t in hits])[0],
        }
        return {"address": address, "page": page or hits[0][2]} | more if hits else {}


def position(place: str) -> Point | None:
    """Where a town lies, from the postal codes that come with the app."""
    return town_of(place) or at_town(place)
