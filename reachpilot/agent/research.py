"""Research agent: reads an organisation's own website and extracts verifiable facts."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from reachpilot.dedupe import registrable_domain
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher, PageResult, start_url

PRIORITY = ("impressum", "imprint", "kontakt", "contact", "karriere", "jobs", "career", "ueber-uns", "about", "team")
MAX_CHARS = 12_000
GENERIC = {"online", "eigene", "eigenes", "eigener", "vorhanden", "mindestens", "maximal", "moeglich", "restaurant", "betrieb"}


class LinkChoice(BaseModel):
    urls: list[str] = Field(default_factory=list, description="Up to 3 URLs from the list worth reading next.")


class OrgFacts(BaseModel):
    summary: str = Field(
        description="German, one or two sentences: what kind of organisation it is, what it offers and for whom, e.g. 'Familienbetrieb mit Hofladen, "
        "verkauft Eier, Milch und Gemüse an Haushalte und Gastronomie.'"
    )
    products_or_services: list[str] = Field(default_factory=list)
    hiring: bool | None = None
    open_roles: list[str] = Field(default_factory=list)
    size_hint: str | None = None
    emails: list[str] = Field(default_factory=list, description="Only addresses written on the pages.")
    phones: list[str] = Field(default_factory=list)
    contact_form_url: str | None = None
    relevant_quotes: list[str] = Field(default_factory=list, description="Short quotes relevant to the user's offer.")


@dataclass
class ResearchResult:
    status: str  # ok | partial | failed
    facts: OrgFacts | None = None
    sources: list[str] = field(default_factory=list)
    reason: str = ""


PICK_SYSTEM = """You research an organisation for the user. From the list of links on its website, choose up to 3
pages that most likely contain: contact data (Impressum/Kontakt), open positions (Karriere/Jobs) or what the
organisation does. Only return URLs from the list."""

FACTS_SYSTEM = """Extract facts about the organisation from the page texts. Use ONLY information written in the
texts; never guess. Emails and phone numbers must be copied exactly as written. If something is unknown, leave
it empty or null. relevant_quotes: up to 3 short quotes that relate to the user's offer."""

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _same_site(url: str, start: str) -> bool:
    return urlsplit(url).scheme in ("http", "https") and registrable_domain(url) == registrable_domain(start)


def _heuristic_links(links: list[tuple[str, str]], k: int) -> list[str]:
    ranked = []
    for url, text in links:
        hay = (url + " " + text).lower()
        for i, word in enumerate(PRIORITY):
            if word in hay:
                ranked.append((i, url))
                break
    out: list[str] = []
    for _, url in sorted(ranked):
        if url not in out:
            out.append(url)
    return out[:k]


def _topic_links(links: list[tuple[str, str]], profile: TargetProfile, k: int) -> list[str]:
    words = {w[:7] for c in profile.must_have + profile.nice_to_have for w in re.findall(r"[a-z]{6,}", fold(c)) if w not in GENERIC}
    paths = [(url, fold(urlsplit(url).path + " " + text)) for url, text in links]
    return list(dict.fromkeys(url for url, hay in paths if any(w in hay for w in words)))[:k]


def _verify(facts: OrgFacts, corpus: str, known_urls: set[str]) -> OrgFacts:
    low = corpus.lower()
    digits = _digits(corpus)
    emails = [e for e in dict.fromkeys(x.strip() for x in facts.emails) if EMAIL.fullmatch(e) and e.lower() in low]
    phones = [p for p in dict.fromkeys(facts.phones) if len(_digits(p)) >= 6 and _digits(p) in digits]
    form = facts.contact_form_url if facts.contact_form_url in known_urls else None
    return facts.model_copy(update={"emails": emails, "phones": phones, "contact_form_url": form})


@dataclass
class Reading:
    """Pages of one organisation, before any fact is extracted."""

    pages: list[PageResult] = field(default_factory=list)
    links: set[str] = field(default_factory=set)
    reason: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(f"### {p.url}\n{p.text}" for p in self.pages)[:MAX_CHARS]


def read_pages(cand: Candidate, profile: TargetProfile, fetcher: Fetcher, llm: LLMProvider | None, max_pages: int = 4) -> Reading:
    if cand.description:  # the full posting is the best source; no need to crawl a careers portal
        return Reading([PageResult(cand.source_url, ok=True, text=cand.description)])
    start = start_url(cand.website or cand.raw.get("job_url"))
    if not start:
        return Reading(reason="Keine Website bekannt")
    home = fetcher.get(start)
    if not home.ok:
        return Reading(reason=f"Website: {home.reason}")
    pages = [home]
    site_links = [(u, t) for u, t in home.links if _same_site(u, home.url) and u.rstrip("/") != home.url.rstrip("/")]
    site_links = list(dict.fromkeys(site_links))[:80]
    allowed = {u for u, _ in site_links}

    # pages about the user's own criteria first (e.g. "Reservierung"), then contact data
    choice = _topic_links(site_links, profile, 1)
    choice += [u for u in _heuristic_links(site_links, max_pages) if u not in choice][: max_pages - 1 - len(choice)]
    if llm and site_links and len(choice) < min(2, max_pages - 1):  # unusual page names: let the model choose
        listing = "\n".join(f"- {u} ({t})" for u, t in site_links)
        try:
            picked = llm.complete(PICK_SYSTEM, f"User offer: {profile.offer_summary}\n\nLinks:\n{listing}", LinkChoice)
            choice += [u for u in picked.urls if u in allowed and u not in choice]
        except LLMError:
            pass
    notes = []
    for url in choice[: max_pages - 1]:
        p = fetcher.get(url)
        if p.ok:
            pages.append(p)
        else:
            notes.append(f"{url}: {p.reason}")
    return Reading(pages, allowed, "; ".join(notes))


def extract_facts(cand: Candidate, profile: TargetProfile, reading: Reading, llm: LLMProvider) -> ResearchResult:
    if not reading.pages:
        return ResearchResult("partial", reason=reading.reason)
    corpus, urls = reading.text, [p.url for p in reading.pages]
    user = f"User offer: {profile.offer_summary}\nOrganisation: {cand.name} ({cand.city})\n\n{corpus}"
    try:
        facts = llm.complete(FACTS_SYSTEM, user, OrgFacts)
    except LLMError as e:
        return ResearchResult("partial", sources=urls, reason=f"Auswertung fehlgeschlagen: {e}")
    return ResearchResult("ok", facts=_verify(facts, corpus, set(urls) | reading.links), sources=urls, reason=reading.reason)


def research(cand: Candidate, profile: TargetProfile, fetcher: Fetcher, llm: LLMProvider, max_pages: int = 4) -> ResearchResult:
    return extract_facts(cand, profile, read_pages(cand, profile, fetcher, llm, max_pages), llm)
