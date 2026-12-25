"""The quick search: a complete result in under 20 seconds on a laptop.

A language model that writes an answer needs seconds for every match. Measured on 115 real job titles (scripts/evaluate_titles.py), comparing
words and meanings sorted them better than Llama 3.1 and took one second instead of two minutes. So code and a small embedding model decide,
and the language model only improves the texts afterwards, while the user is already looking at the results."""

import logging
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

import numpy as np

from reachpilot.agent.research import Reading
from reachpilot.agent.skim import skim
from reachpilot.embed import Embedder, HashEmbedder, fold
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

log = logging.getLogger(__name__)
SKIM_SECONDS = 4.5
READ_SECONDS = 6.5
SEEK_SECONDS = 8.0  # when the website of a company has to be found first
READERS = 48  # different websites at the same time; one website never gets two requests at once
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
NEIGHBOURS = [  # titles for much the same work. Asked for when a search for one of them finds next to nothing
    ["Data Science", "Datenanalyse", "Data Analyst", "Machine Learning", "Business Intelligence"],
    ["Künstliche Intelligenz", "KI", "Machine Learning", "Data Science"],
    ["Backend-Entwicklung", "Softwareentwicklung", "Python", "Java", "Informatik", "Software Engineer", "Developer", "Programmierung"],
    ["Frontend", "Webentwicklung", "Softwareentwicklung", "Developer"],
    ["Systemadministration", "IT-Support", "Fachinformatik", "Netzwerktechnik"],
    ["Projektmanagement", "Projektleitung", "Project Manager", "Product Owner"],
    ["Vertrieb", "Sales", "Account Manager", "Kundenberatung"],
    ["Koch", "Küche", "Beikoch", "Küchenhilfe"],
    ["Kellner", "Service", "Gastronomie", "Restaurantfachkraft"],
    ["Maschinenbau", "Konstruktion", "Mechatronik", "Ingenieur"],
    ["Fahrer", "Kurier", "Berufskraftfahrer", "Auslieferung"],
    ["Marketing", "Online Marketing", "Social Media", "Content", "Kommunikation"],
    ["Personalwesen", "Recruiting", "Human Resources", "HR"],
    ["Buchhaltung", "Finanzbuchhaltung", "Rechnungswesen", "Controlling"],
    ["Grafikdesign", "Mediengestaltung", "UX Design"],
    ["Sekretariat", "Assistenz", "Büromanagement", "Sachbearbeitung"],
    ["Verkauf", "Einzelhandel", "Kasse"],
    ["Lager", "Logistik", "Kommissionierung"],
    ["Elektriker", "Elektroniker", "Elektroinstallation"],
    ["Erzieher", "Kinderpflege", "Pädagogische Fachkraft"],
    ["Pflegefachkraft", "Altenpflege", "Krankenpflege"],
]
FEW = 15  # employers


def neighbours(titles: list[str]) -> list[str]:
    asked = {fold(t) for t in titles}
    groups = [g for g in NEIGHBOURS if asked & {fold(x) for x in g}]
    return list(dict.fromkeys(x for g in groups for x in g if fold(x) not in asked))[:7]


_NOISE = re.compile(r"\((?:[mwdfxiMWDFX*,/| ]|gn)+\)|\b(?:Teilzeit|Vollzeit|Werkstudent\S*|Praktikant\S*|Praktikum|Minijob|ab sofort)\b", re.I)


class Hurry:
    """The small model with a purse of seconds. While the big model occupies the graphics card, a question can take long:
    when the purse is empty, the words alone decide the rest."""

    def __init__(self, matcher: Embedder, seconds: float) -> None:
        self.matcher, self.left = matcher, seconds

    def embed(self, texts: list[str]) -> np.ndarray:
        if self.left <= 0.1:
            raise TimeoutError("no time left")
        start = time.monotonic()
        try:
            return self.matcher.embed(texts, timeout=self.left)
        finally:
            self.left -= time.monotonic() - start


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


def sort_by_topic(topics: list[str], cands: list[Candidate], matcher: Embedder | None) -> list[Candidate]:
    """Contracts and research projects about a topic. The titles of EU projects are English, the user's words mostly German: the small
    model compares meanings across languages, and without it only equal words count."""
    texts = [f"{c.raw['occasion']['title']}. {c.raw.get('about', '')[:300]}" for c in cands]
    if not texts:
        return []
    asked = [KNOWN.get(t.lower(), t) for t in topics]
    score = (WORDS.embed(texts) @ WORDS.embed(asked).T).max(axis=1)
    enough = 0.12
    if matcher:
        first = sorted(range(len(cands)), key=lambda i: (-score[i], -cands[i].raw["occasion"]["strength"]))[:TITLES]
        try:
            want = matcher.embed([f"task: search result | query: {t}" for t in asked])
            told = matcher.embed([f"title: none | text: {texts[i]}" for i in first])
            meaning = np.zeros(len(texts))
            meaning[first] = (told @ want.T).max(axis=1)
            score, enough = 0.3 * score + meaning, 0.36
        except Exception as e:
            log.warning("small model not available: %s", e)
    for cand, value in zip(cands, score, strict=True):
        cand.match = "exact" if value >= enough + 0.06 else "related" if value >= enough else "different"
        cand.raw["occasion"]["strength"] = round(0.4 * cand.raw["occasion"]["strength"] + 0.6 * min(float(value) / (enough + 0.2), 1), 3)
    return [c for c in cands if c.match != "different"]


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


def read_each(cands: list[Candidate], read, fetcher, seconds: float = READ_SECONDS) -> Iterator[tuple[Candidate, Future[Reading]]]:
    """Every website as soon as it is read, so that the first match appears after a second and not with the slowest one.
    When nearly all are through, the rest gets one more second and is then judged by the start page, which is known already."""
    until = time.monotonic() + seconds
    pool = ThreadPoolExecutor(max_workers=READERS)
    jobs = {pool.submit(read, c, until): c for c in cands}
    open_, late = set(jobs), False
    while open_ and (left := until - time.monotonic()) > 0:
        now, open_ = wait(open_, timeout=min(left, 0.3), return_when=FIRST_COMPLETED)
        yield from ((jobs[job], job) for job in now)
        if not late and len(open_) <= 0.2 * len(jobs):
            until, late = min(until, time.monotonic() + 1), True
    pool.shutdown(wait=False, cancel_futures=True)
    for job in open_:
        known = fetcher.known(jobs[job].website)
        answer: Future[Reading] = Future()
        answer.set_result(Reading([known]) if known else Reading(reason="Website antwortet zu langsam"))
        yield jobs[job], answer


def prepare(profile: TargetProfile, services, limit: int = 400) -> None:
    """While the user checks the form: ask the map, load the start pages and wake up the small model."""
    from reachpilot.pipeline import PLACES, shortlist

    if services.matcher:
        services.matcher.embed(["wach"])
    for name in ("vergabe", "cordis", "ausschreibungen"):
        if name in {PLACES.get(x) for x in profile.sources} and hasattr(services.sources.get(name), "warm"):
            services.sources[name].warm()  # the archives are loaded once a day or once a month
    source = services.sources.get("openstreetmap")
    if (profile.mode == "job_application" and not profile.from_map) or not profile.industries or not profile.regions or not hasattr(source, "warm"):
        return
    source.warm(profile)
    skim(shortlist(source.search(profile, limit), profile, services), profile, services.fetcher)
