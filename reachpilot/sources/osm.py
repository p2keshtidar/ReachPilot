"""Organisations from OpenStreetMap (Nominatim for the city, Overpass for the places)."""

import hashlib
import json
import logging
import math
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path

import httpx

from reachpilot.city import City
from reachpilot.geo import bearing, km_between
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import NAMED, is_known_industry, of_kind, osm_filters, single_tags
from reachpilot.sources.tiles import filter_of, held, rings

log = logging.getLogger(__name__)
PLENTY = 40  # places of one kind


class OSMSource:
    name = "openstreetmap"
    NOMINATIM = "https://nominatim.openstreetmap.org/search"
    REVERSE = "https://nominatim.openstreetmap.org/reverse"
    LOOKUP = "https://nominatim.openstreetmap.org/lookup"
    OVERPASS = "https://overpass-api.de/api/interpreter"
    cache: Path | None = None
    city: City | None = None
    gap_s = 1.1  # the public server allows one request per second
    pauses = (5, 15, 30)  # seconds between attempts
    patience = 20.0  # seconds to wait for a turn at the server

    DETAIL_DAYS, KEEP_DAYS, KEEP_FILES = 30, 7, 60  # shops do not move every week, and the public map server is often slow

    def __init__(self, client: httpx.Client, user_agent: str, cache: Path | None = None, city: City | None = None) -> None:
        """cache: folder for answers of the map server. A repeated search then starts at once and spares the server.
        city: the squares of the map with every named place, for the times when the server is busy."""
        self.client, self.headers, self.cache, self.city = client, {"User-Agent": user_agent}, cache, city
        self._turn, self._next = threading.Lock(), 0.0
        self._busy: dict[str, threading.Lock] = {}

    def _kept(self, question: str, ask: Callable[[], list]) -> list:
        """The answer from the folder, or a new one. Two threads with the same question share one request."""
        if self.cache is None:
            return ask()
        name = hashlib.sha256(question.encode()).hexdigest()[:24]
        file = self.cache / f"{name}.json"
        with self._busy.setdefault(name, threading.Lock()):
            try:
                if time.time() - file.stat().st_mtime < self.KEEP_DAYS * 86400:
                    return json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            answer = ask()
            if answer:  # nothing found can also mean a hiccup of the server
                try:
                    self.cache.mkdir(parents=True, exist_ok=True)
                    part = file.with_suffix(".part")
                    part.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
                    part.replace(file)
                    for old in sorted(self.cache.glob("*.json"), key=lambda f: -f.stat().st_mtime)[self.KEEP_FILES :]:
                        old.unlink(missing_ok=True)
                except OSError as e:
                    log.warning("map cache not written: %s", e)
            return answer

    def count(self, profile: TargetProfile) -> int:
        """How many there are around the first town. The tiles know most kinds at once, for the others the map server is asked."""
        rules = osm_filters(profile.industries, profile.keywords)
        if self.city is None or not all(held(f) for f in rules):
            return len(self.search(profile, 5000))
        fits = filter_of(rules, of_kind(profile.industries, NAMED))
        start, found = time.monotonic(), []
        for found, _ in rings(self.city, self._geocode(profile.regions[0]), min(profile.radius_km, 50), fits):  # noqa: B007
            if time.monotonic() - start > 6:
                break
        return len(found)

    def warm(self, profile: TargetProfile) -> None:
        """Asks the map while the user still checks the form. Only the place and the kind of business are sent, as in the search itself."""
        for region in profile.regions[:3]:
            self._elements(region, profile)

    def is_town(self, name: str) -> bool:
        """'in Teilzeit' names no town, 'in Freiburg' does. The answer is kept and used again by the search."""
        try:
            self._geocode(name)
            hits = self._kept(f"place {name}", list)
        except ValueError:
            return False
        except httpx.HTTPError:
            return True  # without the map the user decides in the form
        return hits[0].get("class") in ("place", "boundary", None)

    def _geocode(self, place: str) -> tuple[float, float]:
        def ask() -> list:
            if not self._turn.acquire(timeout=self.patience):
                raise httpx.PoolTimeout("too many places at once")
            try:  # its rules allow one question a second, for all users together
                time.sleep(max(0.0, self._next - time.monotonic()))
                self._next = time.monotonic() + self.gap_s
            finally:
                self._turn.release()
            r = self.client.get(self.NOMINATIM, params={"q": place, "format": "json", "limit": "1"}, headers=self.headers, timeout=30)
            r.raise_for_status()
            return r.json()

        hits = self._kept(f"place {place}", ask)
        if not hits:
            raise ValueError(f"Ort nicht gefunden: {place}")
        return float(hits[0]["lat"]), float(hits[0]["lon"])

    def position(self, place: str) -> tuple[float, float] | None:
        """Where a town lies, for sources that have no map of their own."""
        try:
            return self._geocode(place)
        except (httpx.HTTPError, ValueError):
            return None

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        if not profile.regions:
            raise ValueError("Kein Ort angegeben")
        found: dict[str, Candidate] = {}
        for region in profile.regions[:3]:
            for c in self._search_place(region, profile):
                old = found.get(c.source_url)
                if old is None or (c.distance_km or 0) < (old.distance_km or 0):
                    found[c.source_url] = c
        return sorted(found.values(), key=lambda c: c.distance_km or 0)[:limit]

    def locate(self, cand: Candidate) -> str:
        """The address at the position on the map, for entries that do not carry one. At most one request per second."""
        place = cand.raw.get("_place") or {}
        if "lat" not in place:
            return ""
        with self._turn:
            time.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + self.gap_s
            try:
                r = self.client.get(
                    self.REVERSE, params={"lat": place["lat"], "lon": place["lon"], "format": "json", "zoom": "18"}, headers=self.headers, timeout=10
                )
                r.raise_for_status()
                a = r.json().get("address") or {}
            except (httpx.HTTPError, ValueError):
                return ""
        town = next((a[k] for k in ("city", "town", "village", "municipality") if a.get(k)), "")
        return (
            f"{a['road']} {a['house_number']}, {a['postcode']} {town}"
            if a.get("road") and a.get("house_number") and a.get("postcode") and town
            else ""
        )

    def _overpass(self, query: str) -> httpx.Response:
        """The public server is often busy for a moment (429, 502, 504): wait and try again before giving up."""
        for pause in (*self.pauses, None):
            r = self.client.post(self.OVERPASS, data={"data": query}, headers=self.headers, timeout=90)
            if pause is None or (r.status_code != 429 and r.status_code < 500):
                break
            time.sleep(pause)
        r.raise_for_status()
        return r

    def search_quick(self, profile: TargetProfile, limit: int, patience: float = 2.5) -> list[Candidate]:
        """Within seconds, however busy the map server is. Its full answer if it comes in time, and it is kept for the next search in any case.
        Meanwhile the places are read from the map tiles; for trades the tiles do not know, the address search gives a selection."""
        answer: Future[list[Candidate]] = Future()

        def ask() -> None:
            try:
                answer.set_result(self.search(profile, limit))
            except BaseException as e:
                answer.set_exception(e)

        def answered() -> bool:
            return answer.done() and answer.exception() is None

        start = time.monotonic()
        threading.Thread(target=ask, daemon=True).start()
        wait([answer], timeout=0.2)  # known from an earlier search
        tiles = [(r, *self._on_tiles(r, profile, limit, start + 2 * patience, answered)) for r in profile.regions[:2]]
        found: dict[str, Candidate] = {}

        def add(cands: list[Candidate]) -> None:
            for c in cands:
                found.setdefault(c.source_url, c)

        rest = self._unseen(profile, sum(len(places) for *_, places in tiles))
        try:  # when the tiles know it all, nobody waits for the server
            add(answer.result(timeout=max(0.0, start + patience - time.monotonic()) if rest else 0))
        except Exception as e:  # too slow or too busy
            log.info("map not ready: %s", type(e).__name__)
        whole = bool(found)
        for region, lat, lon, places in tiles:
            new = [e for e in places if self._page(e) not in found]
            if whole:  # places only their name gives away; their details were not asked for yet
                self._look_up(new, start + 2 * patience)
            add(self._candidates(region, profile, lat, lon, new))
        if whole:
            return self._nearest(found, limit)
        for region in profile.regions[:2]:
            add(self._selection(region, profile, rest))
        if len(found) < 5:  # a rare trade: worth a few more seconds, but nobody waits for a minute
            try:
                add(answer.result(timeout=4 if found else 11))
            except TimeoutError:
                if not found:
                    raise TimeoutError("die Karte antwortet gerade nicht, versuch es in einer Minute noch einmal") from None
            except Exception as e:
                if not found:
                    raise
                log.info("map gave up: %s", e)
        return self._nearest(found, limit)

    @staticmethod
    def _nearest(found: dict[str, Candidate], limit: int) -> list[Candidate]:
        return sorted(found.values(), key=lambda c: c.distance_km or 0)[:limit]

    @staticmethod
    def _page(place: dict) -> str:
        return f"https://www.openstreetmap.org/{place['type']}/{place['id']}"

    def _unseen(self, profile: TargetProfile, many: int) -> list[str]:
        """The questions the tiles left open. Where they already found plenty of a kind, its rarer second name on the map can wait."""
        if self.city is None:
            return osm_filters(profile.industries, profile.keywords)
        out: list[str] = []
        for kind in profile.industries or [""]:
            rules = osm_filters([kind] if kind else [], profile.keywords)
            if many < PLENTY or not any(held(f, whole=False) for f in rules):
                out += [f for f in rules if not held(f) and f not in out]
        return out

    def _on_tiles(self, region: str, profile: TargetProfile, limit: int, until: float, done: Callable[[], bool]) -> tuple[float, float, list[dict]]:
        """The places the map tiles name, the closest first. While further squares are loading, website, phone and address of the closest ones
        are looked up, until the map server has answered or the time is over."""
        rules = [f for f in osm_filters(profile.industries, profile.keywords) if held(f, whole=False)]
        named = of_kind(profile.industries, NAMED)
        if self.city is None or not (rules or named):
            return 0.0, 0.0, []
        start, found, asked, jobs = time.monotonic(), [], 0, []
        pool = ThreadPoolExecutor(1)
        try:
            lat, lon = self._geocode(region)
            for found, sure in rings(self.city, (lat, lon), min(profile.radius_km, 50), filter_of(rules, named)):  # noqa: B007
                certain = sum(e["km"] <= sure for e in found)
                while asked + 50 <= certain and not done():
                    jobs.append(pool.submit(self._look_up, found[asked : asked + 50], until))
                    asked += 50
                if certain >= min(limit, 250) or time.monotonic() - start > (1.0 if done() else 2.5):
                    break
            if not done():
                jobs.append(pool.submit(self._look_up, found[asked:], until))
            while not done() and time.monotonic() < until and not all(j.done() for j in jobs):
                wait(jobs, timeout=0.1)
            return lat, lon, found
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.info("no map tiles: %s", type(e).__name__)
            return 0.0, 0.0, []
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _look_up(self, places: list[dict], until: float) -> None:
        """What OpenStreetMap knows about places given by their number, 50 with one question. The answers are remembered."""
        known = self._remembered([self._page(e) for e in places])
        new = []
        for e in places:
            if (tags := known.get(self._page(e))) is None:
                new.append(e)
            else:
                e["tags"] = tags | e["tags"]
        for i in range(0, len(new), 50):
            if time.monotonic() > until:
                return
            part = {(e["type"], e["id"]): e for e in new[i : i + 50]}
            try:
                hits = self._ask_addresses(self.LOOKUP, {"osm_ids": ",".join(f"{sort[0].upper()}{number}" for sort, number in part)})
            except (httpx.HTTPError, ValueError) as e:
                log.info("no details: %s", type(e).__name__)
                return
            told = {self._page(e): {} for e in part.values()}
            for hit in hits:
                if e := part.get((hit.get("osm_type"), hit.get("osm_id"))):
                    told[self._page(e)] = self._tags(hit)
                    e["tags"] = self._tags(hit) | e["tags"]
            self._remembered([], told)

    def _remembered(self, pages: list[str], new: dict[str, dict] | None = None) -> dict[str, dict]:
        """Details of places from earlier searches; new ones are added."""
        if self.cache is None:
            return {}
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.cache / "places.db", timeout=5)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS place (page TEXT PRIMARY KEY, day INTEGER, tags TEXT)")
                today = int(time.time() // 86400)
                if new:
                    db.execute("DELETE FROM place WHERE day < ?", (today - self.DETAIL_DAYS,))
                    rows = [(page, today, json.dumps(tags, ensure_ascii=False)) for page, tags in new.items()]
                    db.executemany("INSERT OR REPLACE INTO place VALUES (?, ?, ?)", rows)
                marks = ",".join("?" * len(pages))
                rows = db.execute(f"SELECT page, tags FROM place WHERE page IN ({marks}) AND day >= ?", (*pages, today - self.DETAIL_DAYS))
                return {page: json.loads(tags) for page, tags in rows}
        except (OSError, sqlite3.Error, ValueError) as e:
            log.warning("details not kept: %s", e)
            return {}

    def _ask_addresses(self, url: str, params: dict) -> list[dict]:
        """The address search, at most once per second."""
        with self._turn:
            time.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + self.gap_s
            ask = params | {"format": "jsonv2", "extratags": "1", "addressdetails": "1"}
            r = self.client.get(url, params=ask, headers=self.headers, timeout=8)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def _tags(hit: dict) -> dict:
        """An answer of the address search in the words of the map."""
        a = hit.get("address") or {}
        town = next((a[k] for k in ("city", "town", "village", "municipality") if a.get(k)), "")
        tags = {"addr:street": a.get("road"), "addr:housenumber": a.get("house_number"), "addr:postcode": a.get("postcode"), "addr:city": town}
        return {k: v for k, v in tags.items() if v} | (hit.get("extratags") or {}) | {"name": hit.get("name") or ""}

    def _selection(self, region: str, profile: TargetProfile, rules: list[str], seconds: float = 5.0) -> list[Candidate]:
        """Up to 40 places per question from the address search, which answers within a second. Where there are more, it is asked again for every
        quarter of the area, as long as the time allows."""
        lat, lon = self._geocode(region)
        elements: dict[tuple, dict] = {}

        def around(km: float) -> list:  # a box around the place itself: with its name alone Freiburg in Switzerland answers too
            north, east = km / 111, km / (111 * math.cos(math.radians(lat)))
            return [(tag, (lon - east, lat + north, lon + east, lat - north)) for tag in single_tags(rules)[:4]]

        todo = around(min(profile.radius_km, 25))
        first, until, far = len(todo), time.monotonic() + seconds, profile.radius_km > 25
        while todo and (first > 0 or time.monotonic() < until):
            first -= 1
            (key, value), (w, n, e, s) = todo.pop(0)
            box = ",".join(f"{x:.4f}" for x in (w, n, e, s))
            try:
                hits = self._ask_addresses(self.NOMINATIM, {"q": f"[{key}={value}]", "viewbox": box, "bounded": "1", "limit": "40"})
            except (httpx.HTTPError, ValueError) as problem:
                log.warning("selection failed: %s", problem)
                continue
            for x in hits:
                if x.get("osm_type") and "lat" in x:
                    place = {"type": x["osm_type"], "id": x["osm_id"], "lat": float(x["lat"]), "lon": float(x["lon"])}
                    elements[x["osm_type"], x["osm_id"]] = place | {"tags": self._tags(x) | {"_partial": "yes"}}
            if len(hits) >= 40:
                x, y = (w + e) / 2, (n + s) / 2
                todo += [((key, value), quarter) for quarter in ((w, n, x, y), (x, n, e, y), (w, y, x, s), (x, y, e, s))]
            if not todo and far and len(elements) < 5:  # something rare: also look further away
                todo, far = around(profile.radius_km), False
        found = self._candidates(region, profile, lat, lon, list(elements.values()))
        return [c for c in found if (c.distance_km or 0) <= profile.radius_km]

    def _elements(self, region: str, profile: TargetProfile) -> tuple[float, float, list[dict]]:
        lat, lon = self._geocode(region)
        radius_m = min(profile.radius_km, 50) * 1000
        rules = [f for f in osm_filters(profile.industries, profile.keywords) if "(?" not in f and "\\b" not in f]  # its patterns are simpler
        body = "".join(f"nwr{f}(around:{radius_m},{lat},{lon});" for f in rules)
        query = f"[out:json][timeout:60];({body});out center tags;"
        return lat, lon, self._kept(query, lambda: self._overpass(query).json().get("elements", []))

    def _search_place(self, region: str, profile: TargetProfile) -> list[Candidate]:
        return self._candidates(region, profile, *self._elements(region, profile))

    def _candidates(self, region: str, profile: TargetProfile, lat: float, lon: float, elements: list[dict]) -> list[Candidate]:
        certain = any(is_known_industry(i) for i in profile.industries)
        out: list[Candidate] = []
        for el in elements:
            tags = el.get("tags", {})
            if not tags.get("name"):
                continue
            pos = el if "lat" in el else el.get("center") or {}
            km = round(km_between(lat, lon, pos["lat"], pos["lon"]), 1) if "lat" in pos else None
            place = {}
            if km is not None:
                place = {"km": km, "deg": bearing(lat, lon, pos["lat"], pos["lon"]), "from": region, "lat": pos["lat"], "lon": pos["lon"]}
            out.append(
                Candidate(
                    name=tags["name"],
                    city=tags.get("addr:city", ""),
                    website=tags.get("website") or tags.get("contact:website"),
                    email=tags.get("email") or tags.get("contact:email"),
                    phone=tags.get("phone") or tags.get("contact:phone"),
                    source=self.name,
                    source_url=self._page(el),
                    distance_km=km,
                    match="exact" if certain else "",
                    raw=tags | ({"_place": place} if place else {}),
                )
            )
        return out
