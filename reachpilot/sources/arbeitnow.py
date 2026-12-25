"""A second job board: the free public interface of Arbeitnow. It has no search, so the newest postings are fetched once an hour and searched here.

What somebody looks for therefore never leaves this computer. The makers ask for a link back and no abuse: every match links to its posting."""

import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
from selectolax.lexbor import LexborHTMLParser

from reachpilot.embed import fold
from reachpilot.geo import Point, at_town, km_between, place_from
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

PAGES, KEEP_S = 8, 3600
FIELDS = ("title", "company_name", "location", "remote", "url", "created_at", "description")
ENGLISH = {"cologne": "Köln", "munich": "München", "nuremberg": "Nürnberg", "hanover": "Hannover", "zurich": "Zürich", "vienna": "Wien"}
ENGLISH |= {"frankfurt": "Frankfurt am Main", "freiburg": "Freiburg im Breisgau"}  # several towns are called so, this one is meant
KINDS = {  # how the title says what kind of job it is
    "werkstudent": r"werkstud|working student|student assistant|studentische",
    "praktikum": r"praktik|internship|\bintern\b",
    "ausbildung": r"ausbildung|azubi|apprentice",
    "minijob": r"minijob|aushilfe|geringfuegig",
    "teilzeit": r"teilzeit|part[- ]time",
}
EVERYWHERE = {"deutschland", "germany", "bundesweit", "ganz deutschland", "dach"}
_ANYWHERE = re.compile(r"\s*(?:$|remote|home ?office|deutschland|germany|dach\b|europ|eu\b)", re.I)
SMALL = set("und oder fuer mit der die das im in als junior senior mwd wmd gmbh stelle job the and for entwicklung development".split())


def town_of(location: str) -> Point | None:
    first = re.split(r",|/|\(| - | Office", location)[0].strip()
    return at_town(ENGLISH.get(first.lower(), first)) if first else None


class ArbeitnowSource:
    name = "arbeitnow"
    URL = "https://www.arbeitnow.com/api/job-board-api"

    def __init__(self, client: httpx.Client, position: Callable[[str], Point | None] = at_town, clock=time.monotonic) -> None:
        """position: finds the towns that several places share a name with. 'Frankfurt' is one of them."""
        self.client, self.position, self.clock = client, position, clock
        self._jobs: list[dict] = []
        self._at = -1e9
        self._lock = threading.Lock()

    def _page(self, number: int) -> list[dict]:
        try:
            r = self.client.get(self.URL, params={"page": number}, timeout=8)
            r.raise_for_status()
            jobs = r.json().get("data") or []
            return [{k: j.get(k) for k in FIELDS} for j in jobs if j.get("remote") or town_of(j.get("location") or "")]  # half are elsewhere
        except (httpx.HTTPError, ValueError):
            return []

    def jobs(self) -> list[dict]:
        with self._lock:
            if self.clock() - self._at > KEEP_S:
                with ThreadPoolExecutor(4) as pool:
                    fresh = [j for page in pool.map(self._page, range(1, PAGES + 1)) for j in page]
                if fresh or not self._jobs:
                    self._jobs = fresh
                self._at = self.clock() if fresh else self.clock() - KEEP_S + 120  # after a failure again in two minutes
            return self._jobs

    def enrich(self, cand: Candidate) -> None:
        """The text of a posting from an earlier search, as long as it is among the newest ones."""
        job = next((j for j in self.jobs() if j["url"] == cand.source_url), None)
        if job and not cand.description:
            cand.description = _text(job.get("description"))

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        kind = fold(profile.employment_type)
        wants = [_stems(t) for t in [*profile.job_titles, *(profile.keywords if not profile.job_titles else [])]]
        wants = [w for w in wants if w]
        regions = [r for r in profile.regions[:3] if fold(r) not in EVERYWHERE]
        centres = [(r, p) for r in regions if (p := town_of(r) or self.position(r))]
        if regions and not centres and not profile.remote_ok:  # better nothing than postings from anywhere in the world
            return []
        out = []
        for job in self.jobs():
            title, low = job.get("title") or "", fold(job.get("title") or "")
            if not title or not job.get("company_name") or not any(any(s in low for s in stems) for stems in wants):
                continue
            if kind in KINDS and not re.search(KINDS[kind], low):
                continue
            if kind not in KINDS and re.search("|".join(KINDS[k] for k in ("werkstudent", "praktikum", "ausbildung")), low):
                continue
            point, place, km = town_of(job.get("location") or ""), {}, None
            if centres and point:
                region, centre = min(centres, key=lambda c: km_between(*c[1], *point))
                km = round(km_between(*centre, *point), 1)
                place = {"_place": place_from(centre, point, region)}
            near = km is not None and km <= max(profile.radius_km, 25) if regions else point is not None  # known are German-speaking towns
            from_home = profile.remote_ok and job.get("remote") and (point is not None or _ANYWHERE.match(job.get("location") or ""))
            if not (near or from_home):
                continue
            out.append(
                Candidate(
                    name=job["company_name"],
                    city=(job.get("location") or "").split(",")[0].replace(" Office", "").strip(),
                    title=title,
                    description=_text(job.get("description")),
                    legal_basis="job_posting",
                    source=self.name,
                    source_url=job["url"],
                    distance_km=km,
                    raw=place
                    | {
                        "job_url": job["url"],
                        "published": datetime.fromtimestamp(job.get("created_at") or 0, UTC).date().isoformat(),
                        "remote": bool(job.get("remote")),
                        "position": len(out),
                    },
                )
            )
        return out[:limit]


def _text(html: str | None) -> str:
    body = LexborHTMLParser(html or "").body
    return body.text(separator="\n", strip=True)[:12000] if body else ""


def _stems(title: str) -> list[str]:
    """'Softwareentwicklung' also finds 'Software Engineer': the front of long words is enough."""
    words = [w for w in re.findall(r"[a-z+#]{3,}", fold(title)) if w not in SMALL]
    return [w[:8] if len(w) > 9 else w for w in words]
