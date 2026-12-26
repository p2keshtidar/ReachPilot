"""Research agent: reads an organisation's own website and extracts verifiable facts."""

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from reachpilot.dedupe import registrable_domain
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher, PageResult, first_page, start_url

PRIORITY = ("impressum", "imprint", "legal-notice", "legal notice", "legal")
PRIORITY += ("kontakt", "contact", "karriere", "jobs", "career", "ueber-uns", "about", "team")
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
    # found by contacts_in(), so the model is not asked: code copies an address without a slip and at once
    emails: SkipJsonSchema[list[str]] = Field(default_factory=list)
    phones: SkipJsonSchema[list[str]] = Field(default_factory=list)
    contact_form_url: SkipJsonSchema[str | None] = None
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


def _stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]{4,}", fold(text))}


_CONTACT = re.compile(r"[\w.+-]+@|\d{5,}|\bUhr\b|Telefon|Adresse", re.I)


def _own_facts(text: str, corpus: str, offer: str) -> str:
    """Sentences the pages support. Small models mix up the reader and the organisation: asked by the owner of three cafés, Llama wrote
    that the farm shop runs three cafés. So a word that only the user said, a new number or mostly unknown words rule a sentence out."""
    known, numbers = _stems(corpus), set(re.findall(r"\d+", corpus))
    only_user = _stems(offer) - known
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text.strip()):
        words = _stems(sentence)
        heading = sentence.endswith(":") or len(sentence.split()) < 4 or sentence.startswith("Facts about")
        if heading or _CONTACT.search(sentence) or words & only_user or set(re.findall(r"\d+", sentence)) - numbers:
            continue
        if len(words & known) >= 0.6 * len(words):
            out.append(sentence)
    return " ".join(out[:2])


def _verify(facts: OrgFacts, corpus: str, known_urls: set[str], offer: str = "", name: str = "") -> OrgFacts:
    low, plain, stems = corpus.lower(), " ".join(re.findall(r"[a-z0-9]+", fold(corpus))), _stems(corpus)
    digits = _digits(corpus)

    def named(items: list[str]) -> list[str]:
        return [x for x in dict.fromkeys(items) if _stems(x) and _stems(x) <= stems]

    quotes = [q.strip(' „“"') for q in facts.relevant_quotes]
    offers = named(facts.products_or_services)
    summary = _own_facts(facts.summary, corpus, offer)
    if not _stems(summary) - _stems(name):  # nothing but the name: the checked list of offers says more
        summary = f"Im Angebot: {', '.join(offers[:5])}." if offers else ""
    return facts.model_copy(
        update={
            "summary": summary,
            "products_or_services": offers,
            "open_roles": named(facts.open_roles),
            "relevant_quotes": [q for q in quotes if len(q.split()) >= 3 and " ".join(re.findall(r"[a-z0-9]+", fold(q))) in plain],
            "emails": [e for e in dict.fromkeys(x.strip() for x in facts.emails) if EMAIL.fullmatch(e) and e.lower() in low],
            "phones": [p for p in dict.fromkeys(facts.phones) if len(_digits(p)) >= 6 and _digits(p) in digits],
            "contact_form_url": facts.contact_form_url if facts.contact_form_url in known_urls else None,
        }
    )


@dataclass
class Reading:
    """Pages of one organisation, before any fact is extracted."""

    pages: list[PageResult] = field(default_factory=list)
    links: set[str] = field(default_factory=set)
    reason: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(f"### {p.url}\n{p.text}" for p in self.pages)[:MAX_CHARS]


def read_pages(
    cand: Candidate, profile: TargetProfile, fetcher: Fetcher, llm: LLMProvider | None, max_pages: int = 4, until: float | None = None
) -> Reading:
    """until: no further page is opened after this moment (time.monotonic)."""
    if cand.description:  # the full posting is the best source; no need to crawl a careers portal
        return Reading([PageResult(cand.source_url, ok=True, text=cand.description)])
    start = start_url(cand.website or cand.raw.get("job_url"))
    if not start:
        return Reading(reason="Keine Website bekannt")
    home = first_page(start, fetcher)
    if not home.ok:
        return Reading(reason=f"Website: {home.reason}")
    pages = [home]
    site_links = [(u, t) for u, t in home.links if _same_site(u, home.url) and u.rstrip("/") != home.url.rstrip("/")]
    site_links = list(dict.fromkeys(site_links))[:80]
    allowed = {u for u, _ in site_links}

    # pages about the user's own criteria first (e.g. "Reservierung"), then contact data; who sells needs the imprint most
    proof = [u for u in cand.raw.get("_pages", []) if u in allowed][: max_pages - 1]  # where the skimming found what the user needs
    choice = proof or _topic_links(site_links, profile, 1)
    known = [u for u in _heuristic_links(site_links, max_pages) if u not in choice]
    choice = [*known[:1], *choice, *known[1:]][: max_pages - 1] if profile.mode == "sales" else (choice + known)[: max_pages - 1]
    if llm and site_links and len(choice) < min(2, max_pages - 1):  # unusual page names: let the model choose
        listing = "\n".join(f"- {u} ({' '.join(t.split())})" for u, t in site_links)
        try:
            picked = llm.complete(PICK_SYSTEM, f"User offer: {profile.offer_summary}\n\nLinks:\n{listing}", LinkChoice)
            choice += [u for u in picked.urls if u in allowed and u not in choice]
        except LLMError:
            pass
    notes = []
    for url in choice[: max_pages - 1]:
        if until and time.monotonic() > until:
            break
        p = fetcher.get(url)
        if p.ok:
            pages.append(p)
        else:
            notes.append(f"{url}: {p.reason}")
    return Reading(pages, allowed, "; ".join(notes))


_NOT_FOR_US = re.compile(r"^(datenschutz|dsgvo|dsb|privacy|webmaster|no-?reply|abuse|hostmaster|postmaster|rechnung\w*|invoice)", re.I)
_PHONE = re.compile(r"(?:tel(?:efon)?|fon|phone|mobil|ruf(?:nummer)?|anruf\w*|zentrale)\b[^\d+(\n]{0,15}\n?\s*(\+?[(\d][\d ()/\-–.]{6,22}\d)", re.I)
_JOBS = re.compile(r"^(jobs?|bewerb\w*|karriere|career|personal|recruit\w*|hr|ausbildung)\b", re.I)


@dataclass
class Contacts:
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    form: str | None = None


def contacts_in(reading: Reading, applying: bool = False) -> Contacts:
    """Addresses and numbers exactly as they stand on the pages. applying: the address for applications goes first, otherwise last."""
    text = "\n".join(p.text for p in reading.pages)  # not reading.text, which is cut: the imprint is the last page
    emails = [m.group(0).rstrip(".") for m in EMAIL.finditer(text)]
    unique = {e.lower(): e for e in emails}.values()
    emails = [e for e in unique if not _NOT_FOR_US.search(e) and not e.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"))]
    emails.sort(key=lambda e: bool(_JOBS.search(e)) != applying)
    phones = {_digits(m.group(1)).removeprefix("00").removeprefix("49").lstrip("0"): " ".join(m.group(1).split()) for m in _PHONE.finditer(text)}
    form = next((u for u in sorted(reading.links) if re.search(r"/(kontakt|contact)(formular|-form)?(\.\w+)?/?$", u, re.I)), None)
    return Contacts(emails[:3], [p for d, p in phones.items() if 6 <= len(d) <= 13][:2], form)


def extract_facts(cand: Candidate, profile: TargetProfile, reading: Reading, llm: LLMProvider) -> ResearchResult:
    if not reading.pages:
        return ResearchResult("partial", reason=reading.reason)
    corpus, urls = reading.text, [p.url for p in reading.pages]
    user = (
        f"Organisation: {cand.name} ({cand.city})\n\n{corpus}\n\n"
        f"Only for choosing relevant_quotes, this is about the reader and NOT about {cand.name}: {profile.offer_summary}"
    )
    try:
        facts = llm.complete(FACTS_SYSTEM, user, OrgFacts)
    except LLMError as e:
        return ResearchResult("partial", sources=urls, reason=f"Auswertung fehlgeschlagen: {e}")
    facts = _verify(facts, corpus, set(urls) | reading.links, profile.offer_summary, cand.name)
    found = contacts_in(reading, profile.mode == "job_application")
    facts.emails = list(dict.fromkeys([*found.emails, *facts.emails]))
    facts.phones = found.phones + [p for p in facts.phones if all(_digits(p)[-6:] != _digits(x)[-6:] for x in found.phones)]
    facts.contact_form_url = facts.contact_form_url or found.form
    return ResearchResult("ok", facts=facts, sources=urls, reason=reading.reason)


def research(cand: Candidate, profile: TargetProfile, fetcher: Fetcher, llm: LLMProvider, max_pages: int = 4) -> ResearchResult:
    return extract_facts(cand, profile, read_pages(cand, profile, fetcher, llm, max_pages), llm)
