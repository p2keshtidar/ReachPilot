"""Official open data about companies, kept in one file on this computer.

Awards and open calls come from the federal notice service (Bekanntmachungsservice, CC0), EU research projects from CORDIS (reuse with
attribution, CC BY 4.0). Both offer whole archives for download. So nobody learns which region or trade the user is interested in, and a
search costs no request at all."""

import csv
import io
import logging
import re
import sqlite3
import threading
import time
import zipfile
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import httpx

from reachpilot.embed import fold
from reachpilot.geo import at_postcode, at_town

log = logging.getLogger(__name__)
csv.field_size_limit(10**8)
NOTICES = "https://oeffentlichevergabe.de/api/notice-exports"
NOTICE_PAGE = "https://oeffentlichevergabe.de/ui/de/search/details?noticeId={id}"
CORDIS = "https://cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip"
PROJECT_PAGE = "https://cordis.europa.eu/project/id/{id}"
AGAIN = 600  # seconds until an archive that could not be loaded is asked for again
MONTHS = 3  # how far back awards and calls are kept
SCHEMA = """
create table if not exists state (key text primary key, at real);
create table if not exists award (notice text, version text, name text, city text, postcode text, lat real, lon real, url text, size text, person int,
  title text, about text, cpv text, value real, day text, buyer text, month text);
create table if not exists call (notice text, version text, name text, city text, postcode text, lat real, lon real, url text,
  title text, about text, cpv text, day text, month text);
create table if not exists project (org text, name text, city text, postcode text, street text, country text, lat real, lon real, url text,
  sme int, kind text, role text, money real, id text, acronym text, title text, words text, start text, end text);
create index if not exists award_place on award (lat, lon);
create index if not exists call_place on call (lat, lon);
create index if not exists project_place on project (lat, lon);
"""
_JOINT = re.compile(r"^(?:bietergemeinschaft|bieterkonsortium|arge\b|arbeitsgemeinschaft|bg\b|konsortium|nicht veroeffentlicht|k\. ?a\.|n/a|div)")


def _rows(archive: zipfile.ZipFile, name: str):
    with archive.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"), delimiter=";" if name in ("organization.csv", "project.csv") else ",")


def _line(text: str | None, most: int) -> str:
    return " ".join((text or "").split())[:most]


def _number(text: str | None) -> float:
    try:
        return float((text or "").replace(",", "."))
    except ValueError:
        return 0.0


def _bare(text: str) -> str:
    """'MUNCHEN', 'Muenchen' and 'München' become the same letters."""
    return re.sub(r"[^a-z]", "", fold(text).replace("ae", "a").replace("oe", "o").replace("ue", "u"))


def spot(postcode: str, city: str, country: str = "DE") -> tuple[float, float, str] | None:
    """Position and the proper spelling of the town, from the postal code or, without one, from the name."""
    city = city.strip().title() if city.isupper() else city.strip()
    found = at_postcode(postcode, country) if postcode else None
    if found:
        lat, lon, name = found
        same = _bare(name).startswith(_bare(city)) if _bare(city) else True
        words = name.split()[: max(len(city.split()), 1)] if city else name.split()
        return lat, lon, " ".join(words) if same else city
    point = at_town(city)
    return (*point, city) if point else None


class NotYet(Exception):
    """The archives have never been on this computer and are still on their way."""

    def __init__(self) -> None:
        super().__init__("Die amtlichen Daten werden gerade zum ersten Mal geladen. Such in ein paar Minuten noch einmal, dann sind sie dabei")


class OpenData:
    def __init__(self, client: httpx.Client, folder: Path, today: Callable[[], date] = date.today) -> None:
        self.client, self.file, self.today = client, folder / "open.db", today
        self._locks = {"notices": threading.Lock(), "projects": threading.Lock()}
        self._failed = {"notices": 0.0, "projects": 0.0}

    def _open(self) -> sqlite3.Connection:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.file, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("pragma journal_mode = wal")
        db.executescript(SCHEMA)
        return db

    def _load(self, url: str, params: dict | None = None) -> zipfile.ZipFile:
        r = self.client.get(url, params=params, timeout=180, follow_redirects=True)
        r.raise_for_status()
        return zipfile.ZipFile(io.BytesIO(r.content))

    # --- awards and open calls ---------------------------------------------------------------------------------------------------------

    def _months(self) -> list[str]:
        out, first = [], self.today().replace(day=1)
        for _ in range(MONTHS):
            out.append(f"{first:%Y-%m}")
            first = (first - timedelta(days=1)).replace(day=1)
        return out

    def stale(self, kind: str) -> list[str]:
        """What has to be downloaded: the running month once a day, a past month once, the research projects once a month."""
        if not self.file.exists():
            return self._months() if kind == "notices" else ["projects"]
        with self._open() as db:
            seen = dict(db.execute("select key, at from state").fetchall())
        db.close()
        now = time.time()
        if kind == "projects":
            return [] if now - seen.get("projects", 0) < 30 * 86400 else ["projects"]
        out = []
        for i, month in enumerate(self._months()):
            old = seen.get(month, 0)
            after = time.mktime((self.today().replace(day=1)).timetuple())  # a month is complete once the next one has begun
            if (i == 0 and now - old > 86400) or (i > 0 and old < after):
                out.append(month)
        return out

    def update(self, kind: str) -> bool:
        """Loads what is missing. Two searches at the same time share one download. Shortly after midnight the server has no archive for a while:
        then the search goes on with what is there already and tries again some minutes later."""
        if self._locks[kind].locked() and self._has(kind):  # somebody is loading the news, and until then the state of yesterday is good enough
            return False
        with self._locks[kind]:
            return self._update(kind)

    def beside(self, kind: str, seconds: float) -> None:
        """For somebody who waits for matches: what is old is renewed next to the search. Only what has never been here is waited for, not longer
        than this."""
        lock = self._locks[kind]
        if self.stale(kind) and lock.acquire(blocking=False):
            threading.Thread(target=self._renew, args=(kind,), daemon=True).start()
        if not self._has(kind) and lock.acquire(timeout=seconds):
            lock.release()
        if not self._has(kind):
            raise NotYet

    def _renew(self, kind: str) -> None:
        try:
            self._update(kind)
        except Exception as e:  # the next search tries again
            log.warning("%s could not be loaded: %s", kind, type(e).__name__)
        finally:
            self._locks[kind].release()

    def _update(self, kind: str) -> bool:
        todo, failed = self.stale(kind), None
        if todo and self._has(kind) and time.time() - self._failed[kind] < AGAIN:
            return False
        for step in todo:
            try:
                if kind == "projects":
                    self._projects(self._load(CORDIS))
                else:
                    self._notices(step, self._load(NOTICES, {"pubMonth": step, "format": "csv.zip"}))
            except (httpx.HTTPError, zipfile.BadZipFile) as e:
                failed, self._failed[kind] = e, time.time()
                log.warning("%s could not be loaded: %s", step, type(e).__name__)
        if failed and not self._has(kind):
            raise failed
        return bool(todo)

    def _has(self, kind: str) -> bool:
        if not self.file.exists():
            return False
        with self._open() as db:
            keys = [k for (k,) in db.execute("select key from state")]
        db.close()
        return ("projects" in keys) if kind == "projects" else any(k != "projects" for k in keys)

    def _notices(self, month: str, archive: zipfile.ZipFile) -> None:
        notices = {(r["noticeIdentifier"], r["noticeVersion"]): r for r in _rows(archive, "notice.csv")}
        last: dict[str, str] = {}
        for ident, version in notices:
            last[ident] = max(version, last.get(ident, ""))

        def key(r: dict) -> tuple[str, str] | None:  # only the last version of a notice counts
            k = (r["noticeIdentifier"], r["noticeVersion"])
            return k if last.get(k[0]) == k[1] else None

        about, cpv, value, place = {}, {}, {}, {}
        for r in _rows(archive, "purpose.csv"):
            k = key(r)
            if k and (not r["lotIdentifier"] or k not in about):
                about[k] = (_line(r["title"], 240), _line(r["description"], 900))
        for r in _rows(archive, "classification.csv"):
            if (k := key(r)) and r["classificationType"] == "cpv":
                cpv.setdefault(k, r["mainClassificationCode"])
        for r in _rows(archive, "tender.csv"):
            if k := key(r):
                value[k] = value.get(k, 0.0) + _number(r["tenderValue"])
        for r in _rows(archive, "noticeResult.csv"):
            if (k := key(r)) and _number(r["noticeValue"]) > 1:
                value[k] = _number(r["noticeValue"])
        for r in _rows(archive, "placeOfPerformance.csv"):
            if (k := key(r)) and (r["placePerformancePostCode"] or r["placePerformanceCity"]):
                place.setdefault(k, (r["placePerformancePostCode"], r["placePerformanceCity"]))
        buyers, winners = {}, {}
        for r in _rows(archive, "organisation.csv"):
            k = key(r)
            if not k:
                continue
            if r["organisationRole"] == "buyer":
                buyers.setdefault(k, r)
            if (r["winnerSize"] or r["organisationRole"] == "winner") and r["organisationCountryCode"] in ("DEU", "AUT", "CHE", ""):
                winners.setdefault(k, {})[fold(r["organisationName"])] = r

        awards, calls = [], []
        for k, n in notices.items():
            title, text = about.get(k, ("", ""))
            if last[k[0]] != k[1] or not title:
                continue
            day, buyer = n["publicationDate"][:10], buyers.get(k)
            if n["formType"] == "result":
                won = winners.get(k, {})
                for r in won.values():
                    name = _line(r["organisationName"], 120)
                    where = spot(r["organisationPostCode"], r["organisationCity"], {"AUT": "AT", "CHE": "CH"}.get(r["organisationCountryCode"], "DE"))
                    if not where or not name or _JOINT.match(fold(name)):
                        continue
                    alone = value.get(k, 0.0) if len(won) == 1 else 0.0  # with several winners nobody knows who got how much
                    awards.append(
                        (*k, name, where[2], r["organisationPostCode"], where[0], where[1], _line(r["organisationInternetAddress"], 200))
                        + (r["winnerSize"], int(r["organisationNaturalPerson"] == "true"), title, text, cpv.get(k, ""), alone if alone > 1 else 0.0)
                        + (day, _line(buyer["organisationName"], 120) if buyer else "", month)
                    )
            elif n["formType"] == "competition" and buyer:
                code, city = place.get(k) or (buyer["organisationPostCode"], buyer["organisationCity"])
                where = spot(code, city) or spot(buyer["organisationPostCode"], buyer["organisationCity"])
                if where:
                    name = _line(buyer["organisationName"], 120)
                    site = _line(buyer["organisationInternetAddress"], 200)
                    calls.append((*k, name, where[2], code, where[0], where[1], site, title, text, cpv.get(k, ""), day, month))
        with self._open() as db:
            oldest = self._months()[-1]
            for table, rows in (("award", awards), ("call", calls)):
                db.execute(f"delete from {table} where month = ? or month < ?", (month, oldest))
                if rows:
                    db.executemany(f"insert into {table} values ({','.join('?' * len(rows[0]))})", rows)
            db.execute("insert or replace into state values (?, ?)", (month, time.time()))
        db.close()
        log.info("notices %s: %d awards, %d calls", month, len(awards), len(calls))

    # --- research projects ---------------------------------------------------------------------------------------------------------------

    def _projects(self, archive: zipfile.ZipFile) -> None:
        projects = {
            r["id"]: (r["id"], _line(r["acronym"], 60), _line(r["title"], 240), _line(r["keywords"], 240), r["startDate"], r["endDate"])
            for r in _rows(archive, "project.csv")
        }
        rows = []
        for r in _rows(archive, "organization.csv"):
            project = projects.get(r["projectID"])
            if not project or r["endOfParticipation"] == "true":
                continue
            where = spot(r["postCode"], r["city"], r["country"]) if r["country"] in ("DE", "AT", "CH") else None
            if not where:
                m = re.fullmatch(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", r["geolocation"].replace(" ", "").strip("()"))
                if not m:
                    continue
                where = (float(m[1]), float(m[2]), r["city"].title())
            rows.append(
                (r["organisationID"], _line(r["name"], 160), where[2], r["postCode"], _line(r["street"], 120).title(), r["country"])
                + (where[0], where[1], _line(r["organizationURL"], 200), int(r["SME"] == "true"), r["activityType"], r["role"])
                + (_number(r["ecContribution"]), *project)
            )
        with self._open() as db:
            db.execute("delete from project")
            db.executemany(f"insert into project values ({','.join('?' * 19)})", rows)
            db.execute("insert or replace into state values ('projects', ?)", (time.time(),))
        db.close()
        log.info("research projects: %d participations", len(rows))

    # --- questions -----------------------------------------------------------------------------------------------------------------------

    def near(self, table: str, lat: float, lon: float, km: float, where: str = "", values: tuple = ()) -> list[sqlite3.Row]:
        """Everything in a square around a place. The caller measures the exact distance."""
        high, wide = km / 111, km / 70  # a degree of longitude is about 70 km wide in Germany
        box = (lat - high, lat + high, lon - wide, lon + wide)
        db = self._open()
        try:
            return db.execute(
                f"select * from {table} where lat between ? and ? and lon between ? and ?{' and ' + where if where else ''}", (*box, *values)
            ).fetchall()
        finally:
            db.close()
