"""A second job board: the free public interface of Arbeitnow. It has no search, so the newest postings are fetched once an hour and searched here.

What somebody looks for therefore never leaves this computer. The makers ask for a link back and no abuse: every match links to its posting."""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
from selectolax.lexbor import LexborHTMLParser

from reachpilot.embed import fold
from reachpilot.geo import Point, at_town, km_between, place_from
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

PAGES, KEEP_S = 8, 3600
ENGLISH = {"cologne": "Köln", "munich": "München", "nuremberg": "Nürnberg", "hanover": "Hannover", "frankfurt": "Frankfurt am Main"}
KINDS = {  # how the title says what kind of job it is
    "werkstudent": r"werkstud|working student|student assistant|studentische",
    "praktikum": r"praktik|internship|\bintern\b",
    "ausbildung": r"ausbildung|azubi|apprentice",
    "minijob": r"minijob|aushilfe|geringfuegig",
    "teilzeit": r"teilzeit|part[- ]time",
}
SMALL = set("und oder fuer mit der die das im in als junior senior mwd wmd gmbh stelle job the and for entwicklung development".split())


def town_of(location: str) -> Point | None:
    first = re.split(r",|/|\(| - | Office", location)[0].strip()
    return at_town(ENGLISH.get(first.lower(), first)) if first else None


class ArbeitnowSource:
    name = "arbeitnow"
    URL = "https://www.arbeitnow.com/api/job-board-api"

    def __init__(self, client: httpx.Client, clock=time.monotonic) -> None:
        self.client, self.clock = client, clock
        self._jobs: list[dict] = []
        self._at = -1e9
        self._lock = threading.Lock()

    def _page(self, number: int) -> list[dict]:
        try:
            r = self.client.get(self.URL, params={"page": number}, timeout=8)
            r.raise_for_status()
            return r.json().get("data") or []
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

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        kind = fold(profile.employment_type)
        wants = [_stems(t) for t in [*profile.job_titles, *(profile.keywords if not profile.job_titles else [])]]
        wants = [w for w in wants if w]
        centres = [(r, p) for r in profile.regions[:3] if (p := at_town(r))]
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
            if centres and (km is None or km > max(profile.radius_km, 25)) and not (job.get("remote") and profile.remote_ok):
                continue
            body = LexborHTMLParser(job.get("description") or "").body
            out.append(
                Candidate(
                    name=job["company_name"],
                    city=(job.get("location") or "").split(",")[0].replace(" Office", "").strip(),
                    title=title,
                    description=body.text(separator="\n", strip=True)[:12000] if body else "",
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


def _stems(title: str) -> list[str]:
    """'Softwareentwicklung' also finds 'Software Engineer': the front of long words is enough."""
    words = [w for w in re.findall(r"[a-z+#]{3,}", fold(title)) if w not in SMALL]
    return [w[:8] if len(w) > 9 else w for w in words]
