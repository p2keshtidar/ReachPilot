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
from reachpilot.embed import Embedder, alike, fold
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import INDUSTRY_NAMES, is_known_industry

log = logging.getLogger(__name__)
SKIM_SECONDS = 4.5
READ_SECONDS = 6.5
SEEK_SECONDS = 8.0  # when the website of a company has to be found first
ORDER_SECONDS = 75.0  # the report for a customer may take longer: every missing address is a letter less
READERS = 48  # different websites at the same time; one website never gets two requests at once
PAGES = 3
TITLES = 150  # titles compared by meaning; the word comparison before it takes all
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
    ["Informatik", "Softwareentwicklung", "IT", "Data Science", "Künstliche Intelligenz", "DevOps", "IT-Sicherheit", "Digitalisierung"],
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
FIELDS = [  # every job belongs to one of them. A title that is closer to another field than to the wanted one does not fit
    "Informatik, Softwareentwicklung, IT, Daten, Künstliche Intelligenz",
    "Marketing, Social Media, Werbung, Öffentlichkeitsarbeit",
    "Vertrieb, Verkauf, Kundenberatung",
    "Personalwesen, Recruiting, HR",
    "Buchhaltung, Finanzen, Controlling, Steuerberatung, Wirtschaftsprüfung",
    "Recht, Jura, Compliance",
    "Bau, Architektur, Immobilien, Facility Management",
    "Lager, Logistik, Spedition, Luftfracht",
    "Gastronomie, Küche, Service, Hotel",
    "Pflege, Medizin, Gesundheit",
    "Pädagogik, Soziale Arbeit, Erziehung",
    "Ingenieurwesen, Konstruktion, Elektrotechnik, Maschinenbau",
    "Einkauf, Beschaffung",
    "Projektmanagement, Organisation, Unternehmensberatung",
    "Verwaltung, Büro, Sekretariat, Assistenz",
    "Grafik, Design, Medien, Fotografie",
    "Naturwissenschaft, Labor, Chemie, Biologie",
    "Reise, Tourismus, Veranstaltungen",
    "Sicherheit, Brandschutz, Rettungsdienst",
    "Handwerk, Montage, Produktion",
    "Kundenservice, Callcenter, Empfang",
    "Reinigung, Hausmeister",
    "Fahrer, Kurier, Transport",
    "Umwelt, Nachhaltigkeit, Landwirtschaft",
    "Wissenschaft, Forschung, Lehre",
]
_BUSINESS = ["Controlling, Finanzen", "Marketing", "Vertrieb", "Personalwesen", "Einkauf, Beschaffung", "Projektmanagement, Unternehmensberatung"]
SUBJECTS = {  # what somebody studies is not always the name of a field of work
    "bwl": _BUSINESS,
    "betriebswirtschaft": _BUSINESS,
    "betriebswirtschaftslehre": _BUSINESS,
    "wirtschaftswissenschaften": _BUSINESS,
    "vwl": ["Controlling, Finanzen", "Projektmanagement, Unternehmensberatung", "Wissenschaft, Forschung"],
    "wirtschaftsinformatik": ["Informatik, IT, Daten", "Projektmanagement, Unternehmensberatung"],
    "wirtschaftsingenieurwesen": ["Ingenieurwesen", "Einkauf, Beschaffung", "Logistik", "Projektmanagement, Unternehmensberatung"],
    "mathematik": ["Informatik, Daten", "Finanzen, Controlling"],
    "physik": ["Ingenieurwesen, Elektrotechnik", "Informatik, Daten", "Wissenschaft, Forschung"],
    "psychologie": ["Personalwesen, Recruiting", "Pädagogik, Soziale Arbeit", "Wissenschaft, Forschung"],
    "soziologie": ["Personalwesen, Recruiting", "Pädagogik, Soziale Arbeit", "Wissenschaft, Forschung"],
    "politikwissenschaft": ["Öffentlichkeitsarbeit, Kommunikation", "Verwaltung", "Wissenschaft, Forschung"],
    "germanistik": ["Öffentlichkeitsarbeit, Kommunikation, Redaktion", "Medien"],
    "lehramt": ["Pädagogik, Erziehung"],
}
STUDENTS = ("werkstudent", "praktikum")  # they look for a field, not for one profession, and every posting nearby is compared
FEW = 15  # employers


def neighbours(titles: list[str]) -> list[str]:
    asked = {fold(t) for t in titles}
    groups = [g for g in NEIGHBOURS if asked & {fold(x) for x in g}]
    return list(dict.fromkeys(x for g in groups for x in g if fold(x) not in asked))[:7]


def other_names(wanted: list[str]) -> list[str]:
    """What the field of a student is called in titles: 'Informatik' is also 'Softwareentwicklung', 'IT', 'DevOps' and 'KI'."""
    asked = [part for w in wanted for f in SUBJECTS.get(fold(w), [w]) for part in f.split(", ")]
    low = {fold(a) for a in asked}
    names = [*asked, *(n for f in FIELDS if low & {fold(n) for n in f.split(", ")} for n in f.split(", ")), *neighbours(asked)]
    return list(dict.fromkeys([*names, *(short.upper() for short, long in KNOWN.items() if any(n in long for n in names))]))


_NOISE = re.compile(r"\((?:[mwdfxiMWDFX*,/| ]|gn)+\)|\b(?:Teilzeit|Vollzeit|Werkstudent\S*|Praktikant\S*|Praktikum|Minijob|ab sofort)\b", re.I)


class Hurry:
    """The small model with a purse of seconds. While the big model occupies the graphics card, a question can take long:
    when the purse is empty, the words alone decide the rest. Ollama puts a model to sleep after five minutes, and waking it takes
    longer than the purse lasts. So it is woken at once, while the sources are still being asked."""

    def __init__(self, matcher: Embedder, seconds: float) -> None:
        self.matcher, self.left = matcher, seconds
        threading.Thread(target=self._wake, daemon=True).start()

    def _wake(self) -> None:
        try:
            self.matcher.embed(["wach"])
        except Exception as e:
            log.warning("small model does not wake up: %s", e)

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


def _says_nothing(title: str) -> bool:
    """'Werkstudent (m/w/d)' and not a word about the work."""
    return not re.search(r"\w{2}", _NOISE.sub(" ", title))


def _by_field(titles: list[str], wanted: list[str], matcher: Embedder) -> np.ndarray:
    """How much a title belongs to the wanted field of work and to no other. 346 student jobs from two cities, sorted by hand for two fields:
    ROC-AUC 0.98 and 0.997. Comparing with the wanted words alone gave 0.73 and 0.88: 'DevOps' and 'Informatik' have nothing in common."""
    fields = matcher.embed([f"task: search result | query: {f}" for f in FIELDS])
    asked = matcher.embed([f"task: search result | query: {w}" for w in wanted])
    told = matcher.embed([f"title: none | text: {t}" for t in titles])
    mine = sorted({int(i) for i in (fields @ asked.T).argmax(axis=0)})
    near = told @ fields.T
    own = near[:, mine].max(axis=1)
    return own + np.maximum(own, (told @ asked.T).max(axis=1)) - np.delete(near, mine, axis=1).max(axis=1)


def sort_by_words(profile: TargetProfile, cands: list[Candidate], matcher: Embedder | None) -> None:
    """Sets cand.match from the words and, if the small model is there, from the meaning of the titles."""
    wanted = [w for w in [*profile.job_titles, *profile.keywords] if w.strip()] or [profile.offer_summary]
    wanted = [*profile.job_titles, *(KNOWN[w.lower()] for w in wanted if w.lower() in KNOWN)] or wanted
    titles = [plain_title(c.title or c.name) for c in cands]
    if not titles:
        return
    score = alike(titles, wanted)
    exact, related, students = 0.35, 0.12, fold(profile.employment_type) in STUDENTS
    if matcher and students:
        try:
            field = _by_field(titles, [f for w in wanted for f in SUBJECTS.get(fold(w), [w])], matcher)
            for cand, words, value in zip(cands, score, field, strict=True):
                fits = "exact" if value >= 0.36 or (words >= 0.35 and value > 0.1) else "related" if value >= 0.27 else "different"
                if _says_nothing(cand.title or cand.name):
                    fits = "different" if cand.raw.get("by_kind") else "related"
                cand.match = "related" if fits == "different" and cand.raw.get("names") else fits
            return
        except Exception as e:
            log.warning("small model not available: %s", e)
            matcher = None
    if students:  # without the small model "DevOps" has to be known as a name for "Informatik"
        names = other_names(wanted)
        named = re.compile("|".join(rf"(?<!\w){re.escape(fold(n))}(?!\w)" for n in names))
        for cand, title, value in zip(cands, titles, alike(titles, names), strict=True):
            near = cand.raw.get("names") or named.search(fold(title)) or (value >= 0.3 and not cand.raw.get("by_kind"))
            cand.match = "exact" if value >= exact else "related" if near else "different"
        return
    if matcher:
        first = np.argsort(-score)[:TITLES]
        try:
            asked = matcher.embed([f"task: search result | query: {w}" for w in wanted])
            told = matcher.embed([f"title: none | text: {titles[i]}" for i in first])
            meaning = np.zeros(len(titles))
            meaning[first] = (told @ asked.T).max(axis=1)
            score, exact, related = score + 0.5 * meaning, 0.5, 0.29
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
    score, enough = alike(texts, asked), 0.12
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


def nearest_kind(guessed: list[str], text: str, matcher: Embedder | None) -> list[str]:
    """The language model says "Festorganisation", the map knows an "Eventlocation". The guess and the sentence have to agree on it."""
    if not guessed or not matcher or any(is_known_industry(g) for g in guessed):
        return guessed
    try:
        kinds = matcher.embed([f"title: none | text: {n}" for n in INDUSTRY_NAMES])
        asked = matcher.embed([f"task: search result | query: {q}" for q in (guessed[0], text[:300])])
    except Exception as e:
        log.warning("small model not available: %s", e)
        return guessed
    both = (kinds @ asked.T).sum(axis=1)
    return [INDUSTRY_NAMES[int(both.argmax())]] if both.max() >= 0.68 else guessed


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
    When nearly all are through, the rest gets one more second and is then judged by the start page, which is known already. Places without
    a website are through at once and do not count: three translators with a page among fifteen would have been cut off after a second."""
    until = time.monotonic() + seconds
    pool = ThreadPoolExecutor(max_workers=READERS)
    jobs = {pool.submit(read, c, until): c for c in cands}
    open_, late, slow = set(jobs), False, sum(bool(c.website or c.raw.get("occasion")) for c in cands)
    while open_ and (left := until - time.monotonic()) > 0:
        now, open_ = wait(open_, timeout=min(left, 0.3), return_when=FIRST_COMPLETED)
        yield from ((jobs[job], job) for job in now)
        if not late and len(open_) <= 0.2 * slow:
            until, late = min(until, time.monotonic() + (1 if seconds <= SEEK_SECONDS else seconds / 4)), True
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
    find = getattr(source, "search_quick", source.search)
    skim(shortlist(find(profile, limit), profile, services), profile, services.fetcher)
