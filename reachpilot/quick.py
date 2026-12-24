"""The quick search: a complete result in under 20 seconds on a laptop.

A language model that writes an answer needs seconds for every match. Measured on 115 real job titles (scripts/evaluate_titles.py), comparing
words and meanings sorted them better than Llama 3.1 and took one second instead of two minutes. So code and a small embedding model decide,
and the language model only improves the texts afterwards, while the user is already looking at the results."""

import logging
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait

import numpy as np

from reachpilot.agent.research import Reading, read_pages
from reachpilot.agent.skim import skim
from reachpilot.embed import Embedder, HashEmbedder
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

log = logging.getLogger(__name__)
SKIM_SECONDS = 6.0
READ_SECONDS = 7.0
READERS = 24  # different websites at the same time; one website never gets two requests at once
PAGES = 3
TITLES = 150  # titles compared by meaning; the word comparison before it takes all
WORDS = HashEmbedder()
KNOWN = {  # abbreviations share no letters with what they stand for
    "ki": "Künstliche Intelligenz Machine Learning Data Science",
    "ai": "Künstliche Intelligenz Machine Learning Data Science",
    "it": "Informatik Softwareentwicklung Systemadministration",
    "hr": "Personalwesen Recruiting",
    "mfa": "Medizinische Fachangestellte Arzthelferin",
    "lkw": "Berufskraftfahrer",
}
_NOISE = re.compile(r"\((?:[mwdfxiMWDFX*,/| ]|gn)+\)|\b(?:Teilzeit|Vollzeit|Werkstudent\S*|Praktikant\S*|Praktikum|Minijob|ab sofort)\b", re.I)


def plain_title(title: str) -> str:
    return " ".join(_NOISE.sub(" ", title).split()) or title


def sort_by_words(profile: TargetProfile, cands: list[Candidate], matcher: Embedder | None) -> None:
    """Sets cand.match from the words and, if the small model is there, from the meaning of the titles."""
    wanted = [w for w in [*profile.job_titles, *profile.keywords] if w.strip()] or [profile.offer_summary]
    wanted = [*profile.job_titles, *(KNOWN[w.lower()] for w in wanted if w.lower() in KNOWN)] or wanted
    titles = [plain_title(c.title or c.name) for c in cands]
    if not titles:
        return
    score = (WORDS.embed(titles) @ WORDS.embed(wanted).T).max(axis=1)
    exact, related = 0.35, 0.17
    if matcher:
        first = np.argsort(-score)[:TITLES]
        try:
            asked = matcher.embed([f"task: search result | query: {w}" for w in wanted])
            told = matcher.embed([f"title: none | text: {titles[i]}" for i in first])
            meaning = np.zeros(len(titles))
            meaning[first] = (told @ asked.T).max(axis=1)
            score, exact, related = score + 0.5 * meaning, 0.5, 0.31
        except Exception as e:  # without the small model the words alone still do well
            log.warning("small model not available: %s", e)
    for cand, value in zip(cands, score, strict=True):
        found = "exact" if value >= exact else "related" if value >= related else "different"
        cand.match = "related" if found == "different" and cand.raw.get("names") else found


class Places:
    """Addresses looked up on the map while the websites are being read. The map server allows one question per second."""

    def __init__(self, cands: list[Candidate], sources: dict, seconds: float) -> None:
        self.found: dict[str, str] = {}
        self._until, self._sources = time.monotonic() + seconds, sources
        self._thread = threading.Thread(target=self._ask, args=(cands,), daemon=True)
        self._thread.start()

    def _ask(self, cands: list[Candidate]) -> None:
        for cand in cands:
            locate = getattr(self._sources.get(cand.source), "locate", None)
            if time.monotonic() > self._until:
                return
            if locate and not cand.raw.get("addr:street"):
                self.found[cand.source_url] = locate(cand)

    def locate(self, cand: Candidate) -> str:
        return self.found.get(cand.source_url, "")


def read_all(cands: list[Candidate], profile: TargetProfile, read, fetcher, seconds: float = READ_SECONDS) -> list[Future[Reading]]:
    """Every website gets the same few seconds. Whoever is slower is judged by the start page, which is known already."""
    until = time.monotonic() + seconds
    pool = ThreadPoolExecutor(max_workers=READERS)
    jobs = [pool.submit(read, c, until) for c in cands]
    wait(jobs, timeout=seconds + 0.5)
    pool.shutdown(wait=False, cancel_futures=True)
    out: list[Future[Reading]] = []
    for cand, job in zip(cands, jobs, strict=True):
        if not job.done() or job.cancelled():
            job = Future()
            known = fetcher.known(cand.website)
            job.set_result(Reading([known]) if known else Reading(reason="Website antwortet zu langsam"))
        out.append(job)
    return out


def read_in_time(cand: Candidate, profile: TargetProfile, fetcher, until: float) -> Reading:
    return read_pages(cand, profile, fetcher, None, max_pages=PAGES, until=until)


def prepare(profile: TargetProfile, services, limit: int = 400) -> None:
    """While the user checks the form: ask the map, load the start pages and wake up the small model."""
    if services.matcher:
        services.matcher.embed(["wach"])
    source = services.sources.get("openstreetmap")
    if (profile.mode == "job_application" and not profile.from_map) or not profile.industries or not profile.regions or not hasattr(source, "warm"):
        return
    source.warm(profile)
    from reachpilot.pipeline import shortlist

    skim(shortlist(source.search(profile, limit), profile, services), profile, services.fetcher)
