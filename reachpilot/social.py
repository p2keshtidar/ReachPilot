"""Reach through social media: a posting plan with one draft per platform. ReachPilot writes, people publish.

The model finds topics and writes. Code decides dates and formats, keeps the platform limits and cuts what is not proven."""

import csv
import io
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from itertools import cycle, islice, zip_longest
from typing import Literal

from pydantic import BaseModel, Field, create_model
from sqlmodel import Session, select

from reachpilot.articles import Article, alike, as_post, find_articles, passages, strength
from reachpilot.concepts import get
from reachpilot.embed import Embedder, fold
from reachpilot.frames import composed, frames
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import Campaign, Document, Post
from reachpilot.web.fetcher import Fetcher
from reachpilot.writer import _LINK, _PLACEHOLDER, _SENTENCE, about_the_offer, unsupported_body_sentences

log = logging.getLogger(__name__)


class Platform(BaseModel):
    limit: int  # hard limit of the platform, including hashtags
    words: str  # what we ask the model for
    hashtags: int  # most hashtags we add
    style: str


# Limits checked in December 2026. Instagram allows 5 hashtags since December 2025.
PLATFORMS: dict[str, Platform] = {
    "LinkedIn": Platform(limit=3000, words="80 to 140 words", hashtags=3, style="professional but personal, short paragraphs"),
    "Instagram": Platform(limit=2200, words="40 to 80 words", hashtags=5, style="friendly caption, the first sentence carries the message"),
    "Facebook": Platform(limit=5000, words="40 to 90 words", hashtags=2, style="neighbourly, invites to comment"),
    "X": Platform(limit=280, words="at most 30 words", hashtags=1, style="one single thought, very short"),
    "TikTok": Platform(limit=2200, words="60 to 90 words", hashtags=4, style="spoken text for a 30 second video, short sentences"),
    "Newsletter": Platform(limit=5000, words="100 to 160 words", hashtags=0, style="like a letter to one reader, no hashtags"),
    "Nachbarschaft": Platform(limit=2000, words="40 to 80 words", hashtags=0, style="friendly text for a neighbourhood app"),
    "Kleinanzeige": Platform(limit=4000, words="50 to 90 words", hashtags=0, style="classified ad, clear and complete"),
    "Aushang": Platform(limit=600, words="30 to 60 words", hashtags=0, style="notice for a board, readable at a glance, short sentences"),
    "Profiltext": Platform(limit=500, words="40 to 70 words", hashtags=0, style="short text about oneself, warm and honest"),
}
FORMATS = {  # rotated in code: an offer only every fourth time, otherwise a plan turns into advertising
    # no "tips": without a source the small model invented harmful ones ("cut branches to protect the roof from the sun")
    "Checkliste": "one short opening sentence, then 3 or 4 questions the reader should ask themselves before deciding. Only questions, no answers",
    "Frage": "one honest question to the audience about their everyday life and one sentence that invites them to answer in the comments",
    "Einblick": "a look at how the sender works or what the offer does, using only the facts",
    "Angebot": "the offer itself: what it is, for whom, next step",
    "Termin": "an invitation to the event: what, when and where, exactly as in the facts",
    "Stelle": "an open position: what the work is and whom the sender is looking for, only from the facts",
    "Gesuch": "a personal notice: who is writing, what or whom they are looking for, only from the facts",
    "Profil": "a short, honest introduction of the writer and what they wish for, only from the facts, without clichés",
    "Aufruf": "a call to join in: what for, what people can expect, who is welcome, only from the facts",
}
ARTICLE = "Fachwissen"  # a passage of the sender's own article, word for word, see articles.py
WITH_STEP = ("Angebot", "Termin", "Stelle", "Aufruf", "Gesuch", "Profil")  # these carry the user's own call to action
COUNTDOWN = (28, 21, 14, 7, 3, 1)  # days before an event
GIVES = ("Checkliste", "Frage")
DAYS = {1: [1], 2: [1, 3], 3: [0, 2, 4], 4: [0, 1, 3, 4], 5: [0, 1, 2, 3, 4]}
MAX_POSTS = 24
WEEKDAYS = "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag".split()
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
TONES = ("sachlich", "locker", "persönlich")


class Brief(BaseModel):
    goal: str = ""
    subject: str = ""  # one to four words, for questions such as "Stichwort ...:"
    audience: str = ""
    facts: str = ""  # what may be stated about the sender, in the user's own words
    platforms: list[str] = Field(default_factory=list)
    tone: str = "sachlich"
    voice: str = "ich"  # ich | wir
    address: str = "Sie"  # Sie | du
    avoid: list[str] = Field(default_factory=list)
    use_documents: bool = False  # off by default: the documents may belong to another project
    next_step: str = ""  # what readers should do, e.g. a link
    per_week: int = 2
    weeks: int = 3
    start: str = ""  # ISO date
    concept: str = ""
    event_date: str = ""  # ISO date, only for events
    articles: str = ""  # website, blog or article of the sender's own: good passages become posts
    page: str = ""  # the page of the offer the posts are about
    who: str = ""  # an audience of audiences.txt: then campaign.py writes, for exactly these people


USUAL = ("LinkedIn", "Instagram", "Facebook", "X", "TikTok", "Newsletter")  # what the model may suggest
PlatformName = Literal[USUAL]
BriefDraft = create_model(
    "BriefDraft",
    audience=(str, Field(default="", description="German, at most 15 words: who should see it. Only from the description.")),
    platforms=(
        list[PlatformName],
        Field(default_factory=list, json_schema_extra={"maxItems": 2}, description="The 1 or 2 platforms where this audience is most likely to be."),
    ),
)


class Topic(BaseModel):
    title: str = Field(description="German, 3 to 8 words, concrete.")
    point: str = Field(description="German, one sentence: what the reader takes away.")


class Topics(BaseModel):
    topics: list[Topic] = Field(default_factory=list, json_schema_extra={"maxItems": 12})


class PostText(BaseModel):
    text: str = Field(description="The post in German, without hashtags and without a title.")
    hashtags: list[str] = Field(default_factory=list, json_schema_extra={"maxItems": 5}, description="German or common hashtags, without '#'.")


BRIEF_SYSTEM = """You help someone reach a larger audience on social media. Read the description and suggest who should see the posts and
where these people are. Use only what the description says or clearly implies."""

TOPICS_FOR_THEM = """You plan social media posts in German that people read because they are useful, not because they advertise. Imagine a person
from the AUDIENCE who is thinking about exactly the SUBJECT for the first time. Which questions and doubts does this person have
before deciding for or against it? Each topic is one such question, different and concrete. Do not mention any provider, company
or opening. No topics that need numbers, studies or stories."""

TOPICS_ABOUT_US = """You plan social media posts in German about what someone offers. Suggest topics, each about ONE of the given facts and why
it matters to the AUDIENCE. Do not add anything that is not in the facts."""

POST_SYSTEM = """You write one social media post in German for {platform}: {style}. Length: {words}.
Kind of post: {kind}.
- Write from the view of "{voice}", tone: {tone}. Address the reader as "{address}" throughout.
- About the sender and the offer state ONLY what is in the facts. Leave out what you do not know.
- No numbers, prices, percentages, studies, awards, customer quotes or stories unless they are in the facts.
- No superlatives, no promises of success, no pressure, no placeholders, no emojis in every line.
- No hashtags, links or contact details. Do not send people to a website: that is added later."""

GIVE_FIRST = "This post does not advertise. Do not mention the sender, an offer, a product or a company. Do not write about yourself."

_HYPE = re.compile(
    r"\b(garantier\w*|einzigartig\w*|weltweit führend\w*|marktführer\w*|nr\. ?1|nummer (1|eins)|revolution\w*|risikofrei\w*|"
    r"d(?:ie|as|er) beste[nrsm]?|100 ?%|unschlagbar\w*|gesünder|heilt|schmerzfrei|erfahrene[nr]?|perfekte?[nrs]?|"
    r"experte?n?|expertin|flexib(?:el|le[nrs]?)|innovativ\w*|qualifizierte?[nrs]?|umweltfreundlich\w*|vertrauenswürdig\w*|zuverlässig\w*|"
    r"kompetent\w*|maßgeschneidert\w*)\b",
    re.I,
)
_HEARSAY = re.compile(
    r"\b(studien? (zeig|beleg|sag)\w*|laut (einer )?studie|unsere kunden sagen|ein kunde (sagte|erzählte|berichtet)\w*|viele kunden berichten|"
    r"statistiken? zeig\w*|experten sagen)",
    re.I,
)
_DAY_NAMES = "montag dienstag mittwoch donnerstag freitag samstag sonnabend sonntag".split()
_PRIVATE = re.compile(  # feelings and memories nobody told us about, and openings that have not happened yet
    r"\b(ich persönlich|(ich|wir) lieben?|liebe ich|warum ich|mein weg|meine geschichte|als ich (noch|zum)|ich erinnere|"
    r"jetzt geöffnet|ab sofort)\b",
    re.I,
)
_PROMISES = re.compile(
    r"\b(biete[nt]?|übernehme[nt]?|liefer[ent]+|installier[ent]+|unterstütze[nt]?|kümmer[ent]+|organisier[ent]+|haben|helfen?|achten?|sorgen?|erstellen?|begleiten?)\b",
    re.I,
)
_COUNT_WORDS = r"(?:tipps?|fragen?|schritte?n?|gründe?n?|punkte?n?|ideen?|fehler|minuten?|dinge?n?|wege?n?)"


def _unproven_promise(sentence: str, facts: str) -> bool:
    """'Wir übernehmen den gesamten Prozess': what the sender does must be covered by the facts, mostly word for word."""
    if not (re.search(r"\b(ich|wir|unser\w*|mein\w*)\b", sentence, re.I) and _PROMISES.search(sentence)):
        return False
    common = {"ihnen", "sowie", "gerne", "koennen", "moechten", "unsere", "unserem", "unserer", "unseren", "bieten", "uebernehmen", "haben", "damit"}
    words = [w[:6] for w in re.findall(r"[a-z]{6,}", fold(sentence)) if w not in common]
    return bool(words) and sum(w in fold(facts) for w in words) / len(words) < 0.5


_FREE = r"\b(?:kostenlos\w*|gratis|kostenfrei\w*|umsonst|unverbindlich\w*)\b"
_ROLES = re.compile(r"\b\w*(?:student|studentin|lehrerin|lehrer|mutter|vater|trainerin|trainer|meisterin|meister)\b", re.I)
_FAMILY = re.compile(r"\b(?:meine[mnrs]?|unsere?[mnrs]?) (?:\w+ )?(?:kind\w*|sohn|tochter|frau|mann|familie)\b", re.I)


def _stretched(sentence: str, facts: str) -> bool:
    """'Die erste Stunde ist kostenlos' must not become 'kostenlose Nachhilfe': a free offer keeps the thing that is free."""
    if not re.search(_FREE, sentence, re.I):
        return False
    small = {"nicht", "keine", "einen", "einer", "unser", "sind", "werden", "kann", "koennen"}
    said = [x for line in facts.splitlines() for x in _SENTENCE.split(line) if re.search(_FREE, x, re.I)]
    for fact in said:
        what = {w[:6] for w in re.findall(r"[a-z]{5,}", fold(re.sub(_FREE, " ", fact, flags=re.I))) if w not in small}
        if not what or sum(w in fold(sentence) for w in what) >= len(what) / 2:
            return False
    return True


def _about_the_sender(sentence: str, facts: str) -> bool:
    """'Als Mathematikstudentin', 'meine Kinder': who the sender is, is only said if the user said it."""
    low = fold(facts)
    own = re.search(r"\b(ich|wir|mein\w*|unser\w*)\b", sentence, re.I)
    return bool(own) and any(not re.search(rf"\b{re.escape(fold(m.group(0)))}\b", low) for p in (_ROLES, _FAMILY) for m in p.finditer(sentence))


def in_the_users_words(text: str, facts: str) -> str:
    """'Wir probieren donnerstags' for 'Wir proben donnerstags': a sentence that nearly is a fact becomes the fact itself."""
    lines = [s.strip() for line in facts.splitlines() for s in _SENTENCE.split(line) if len(s.split()) >= 4]
    for sentence in _SENTENCE.split(text):
        words = re.findall(r"\w+", fold(sentence))
        for fact in lines:
            same = SequenceMatcher(None, words, re.findall(r"\w+", fold(fact)), autojunk=False).ratio()
            if 0.75 <= same < 1 and set(re.findall(r"\d+", sentence)) == set(re.findall(r"\d+", fact)):
                text = text.replace(sentence, fact if fact[-1] in ".!?" else f"{fact}.")
                break
    return text


_FORMAL = re.compile(r"(?<![.!?:•\n]\s)(?<!^)\b(Sie|Ihnen|Ihre?[nmrs]?)\b")  # not at the start, where "Sie" can also mean "they"
_CASUAL = re.compile(r"\b(du|dir|dich|deine?[nmrs]?|euch|euer|eure?[nmrs]?)\b", re.I)
_GOAL_LEAK = re.compile(
    r"\b(möchten?|wollen?|will)\b[^.!?]*\b(erreichen|erfahren|gesehen werden|bekannter?|kennt|kennen|gewinnen|verkaufen|anbieten)\b", re.I
)
_AIM = re.compile(r"\bsoll(?:en|te|ten)?\b[^.!?]*\b(?:bekannt\w*|gefunden|gesehen|erfahren|kennen(?:lernen)?|erreichen|erreicht)\b", re.I)
_DATE_TWICE = re.compile(r"\s*\((?:\d\d\.){2}\d{4}\)")
_CLICHE = re.compile(
    r"\bzögern? (Sie )?(bitte )?nicht\b|auf (Ihre|deine|eure) (Anwesenheit|Teilnahme)|mit (uns|mir) in Kontakt|"
    r"auf der Suche nach neuen Herausforderungen|"
    r"^(hey|hallo) (du|sie)\b|nach dir!",
    re.I,
)


def clumsy_sentences(text: str, address: str) -> list[str]:
    """True, but it reads badly: wrong form of address, the user's own aim told to the readers, empty phrases."""
    wrong = _CASUAL if address == "Sie" else _FORMAL
    leaks = (wrong, _GOAL_LEAK, _AIM, _CLICHE)
    return [x.strip() for x in _SENTENCE.split(text) if x.strip() and any(p.search(x) for p in leaks)]


def bad_sentences(text: str, facts: str) -> list[str]:
    """Statements that could mislead readers: invented numbers, links, sources, experience or empty superlatives."""
    low = fold(facts)
    known = set(re.findall(r"\d+(?:[.,]\d+)?", low))
    squeezed = re.sub(r"\s", "", facts.lower())
    bad = unsupported_body_sentences(text, facts)
    for sentence in _SENTENCE.split(text):
        plain = re.sub(r"^\s*\d+[.)]\s*", "", sentence)  # numbering of a list
        plain = re.sub(rf"\b([2-9]|10) (?:\w+ )?{_COUNT_WORDS}\b", "", plain, flags=re.I)  # "3 Tipps"
        numbers = set(re.findall(r"\d+(?:[.,]\d+)?", plain))
        links = [re.sub(r"\s", "", m.lower()).rstrip(".,)!") for m in _LINK.findall(sentence)]
        invented = bool(numbers - known) or bool(links) and any(x not in squeezed for x in links)
        hype = [m.group(0) for m in _HYPE.finditer(sentence) if fold(m.group(0)) not in low]
        hearsay = _HEARSAY.search(sentence) and fold(_HEARSAY.search(sentence).group(0)) not in low
        days = {d for d in _DAY_NAMES if re.search(rf"\b{d}", fold(sentence)) and d not in low}  # "Freitag" when training is on Wednesday
        private = _PRIVATE.search(sentence) and fold(_PRIVATE.search(sentence).group(0)) not in low
        stretched = _stretched(sentence, facts) or _about_the_sender(sentence, facts)
        if invented or stretched or days or hype or private or _unproven_promise(sentence, facts) or hearsay or _PLACEHOLDER.search(sentence):
            bad.append(sentence.strip())
    return list(dict.fromkeys(x for x in bad if x))


def clean_hashtags(tags: list[str], most: int) -> list[str]:
    out: list[str] = []
    for tag in tags:
        word = re.sub(r"[^\wäöüÄÖÜß]", "", tag)
        if 2 < len(word) <= 30 and not word.isdigit() and word.lower() not in {x.lower() for x in out}:
            out.append(word)
    return out[:most]


def assemble(text: str, hashtags: list[str], next_step: str, platform: str) -> str:
    """Text, the user's own call to action and hashtags, always within the limit. Whole sentences are dropped, never words."""
    p = PLATFORMS[platform]
    tail = " ".join(f"#{h}" for h in clean_hashtags(hashtags, p.hashtags))
    step = next_step.strip()
    if len(step) > p.limit // 2:
        step = ""
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"(?<!\w)#[\wäöüÄÖÜß]+", "", text)).strip()
    while True:
        full = "\n\n".join(x for x in (text, step, tail) if x)
        if len(full) <= p.limit:
            return full
        if tail:
            tail = tail.rpartition(" ")[0]
            continue
        parts = [x for x in _SENTENCE.split(text) if x.strip()]
        if len(parts) <= 1:
            raise LLMError(f"Der Text ist zu lang für {platform}.")
        text = text[: text.rindex(parts[-1])].strip()


def schedule(brief: Brief, today: date | None = None) -> list[date]:
    today = today or datetime.now().date()
    if brief.event_date:
        event = date.fromisoformat(brief.event_date)
        return [d for d in (event - timedelta(days=n) for n in COUNTDOWN) if d >= today] or ([event] if event >= today else [])
    if get(brief.concept, "audience").single:  # one text, ready to put up now
        return [date.fromisoformat(brief.start) if brief.start else today]
    try:
        first = date.fromisoformat(brief.start)
    except ValueError:
        first = today + timedelta(days=(7 - today.weekday()) % 7 or 7)  # next Monday
    monday = first - timedelta(days=first.weekday())
    days = [monday + timedelta(weeks=w, days=d) for w in range(brief.weeks + 1) for d in DAYS[min(max(brief.per_week, 1), 5)]]
    return [d for d in days if d >= first][: brief.per_week * brief.weeks]


def _latest(days: list[date], most: int, event: bool) -> list[date]:
    return days[-most:] if event else days[:most]  # close to an event the last days matter most


def suitable(concept: str) -> dict[str, Platform]:
    """Places offered in the form: notices for personal searches, social networks for everything else."""
    personal = get(concept, "audience").single
    first = ("Aushang", "Kleinanzeige", "Nachbarschaft", "Profiltext") if personal else USUAL
    return {k: PLATFORMS[k] for k in (*first, *(k for k in PLATFORMS if k not in first and (personal or k in ("Nachbarschaft", "Aushang"))))}


def slots(brief: Brief, today: date | None = None) -> list[tuple[date, str]]:
    """One date and kind per topic. Every platform gets its own version of the same topic."""
    most = MAX_POSTS // max(len(brief.platforms), 1)
    kinds = get(brief.concept, "audience").kinds
    return [(day, kinds[i % len(kinds)]) for i, day in enumerate(_latest(schedule(brief, today), most, bool(brief.event_date)))]


def find_date(text: str, today: date | None = None) -> str:
    """'am 20. Juni', '20.6.', '20.06.2027': the next such day, as the form needs it. Empty if there is none or more than one."""
    today, low = today or datetime.now().date(), fold(text)
    names = "|".join(fold(m) for m in MONTHS)
    found = {(int(d), [fold(m) for m in MONTHS].index(m) + 1, y) for d, m, y in re.findall(rf"\b(\d{{1,2}})\. ?({names})(?: (\d{{4}}))?\b", low)}
    found |= {(int(d), int(m), y) for d, m, y in re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})?(?!\d)", low)}
    if len(found) != 1:
        return ""
    day, month, year = found.pop()
    try:
        when = date(int(year or today.year), month, day)
        when = when.replace(year=when.year + 1) if when < today and not year else when
    except ValueError:
        return ""
    return when.isoformat() if when >= today else ""


def draft_brief(description: str, llm: LLMProvider, concept: str = "") -> Brief:
    about = get(concept, "audience")
    brief = Brief(goal=description.strip(), concept=concept, platforms=about.platforms)
    if about.single:
        brief.per_week = brief.weeks = 1
    if about.plan == "event":
        brief.event_date = find_date(description)
    try:
        found = llm.complete(BRIEF_SYSTEM, f"Description:\n{description.strip()}", BriefDraft)
    except LLMError as e:
        log.warning("brief draft failed: %s", e)
        return brief
    # an invented age group would steer every post: better leave it empty and ask
    brief.subject = find_subject(brief.goal, llm)
    asks = re.search(r"\b(?:sucht|suchen|braucht|brauchen|will|wollen|möchte\w*)\b", brief.subject)  # "Chor sucht Sänger" is no topic
    if not brief.subject or asks:
        brief.subject = own_thing(brief.goal) or brief.subject
    brief.audience = "" if bad_sentences(found.audience, description) or _somebody(found.audience, description) else found.audience.strip()
    if not re.search(r"\b(maenner|frauen|jungen|maedchen|herren|damen)", fold(description)):  # nobody asked to leave half of them out
        brief.audience = re.sub(r"\b(Männer|Frauen)\b", "Menschen", brief.audience)
    brief.platforms = about.platforms or [p for p in dict.fromkeys(found.platforms) if p in USUAL]
    says_we = re.search(r"\b(wir|uns|unsere?[nmrs]?)\b", description, re.I)
    brief.voice = "wir" if says_we or about.who in ("company", "group") else "ich"
    return brief


class Subject(BaseModel):
    subject: str = Field(default="", description="German, 1 to 4 words from the text, no article: 'Schwimmkurse für Kinder'.")


def find_subject(goal: str, llm: LLMProvider) -> str:
    """What it is about, in the user's own words. Anything the model adds is refused."""
    try:
        found = llm.complete("Name in 1 to 4 words what the text is about. Use words from the text only.", goal, Subject).subject.strip(" .\"'„“")
    except LLMError:
        return ""
    words = re.findall(r"[a-z0-9]+", fold(found))
    known = fold(goal)
    small = {"fuer", "mit", "in", "im", "und", "am", "von", "der", "die", "das", "den", "zu", "zum", "zur"}
    proven = all(w in small or w[:8] in known for w in words)
    return found if words and len(words) <= 5 and proven and found[:1].isupper() else ""


_NAMES = re.compile(r"\b(?:Müller|Schmidt|Schneider|Fischer|Weber|Meyer|Meier|Wagner|Becker|Schulz|Hoffmann|Mustermann|Herr|Frau|Familie)\b")


def _somebody(audience: str, description: str) -> bool:
    """'Müller aus Kassel' is nobody a post is written for."""
    m = _NAMES.search(audience)
    return bool(m) and m[0] not in description


_OWN = re.compile(r"\b(?:[Uu]nser[a-z]{0,2}|[Mm]ein[a-z]{0,2}|[Ee]in(?:e[nmrs]?)?)\s+((?:[a-zäöüß]+e[nrs]?\s+)?[A-ZÄÖÜ][\wäöüß-]{2,})")


def own_thing(goal: str) -> str:
    """'Unser Chor in Bonn sucht ...' is about the Chor."""
    m = _OWN.search(goal)
    return m[1][:1].upper() + m[1][1:] if m else ""


def missing(brief: Brief) -> list[str]:
    out = [f for f in ("goal", "audience", "platforms") if not getattr(brief, f)]
    plan = get(brief.concept, "audience").plan
    if plan in ("offer", "members", "topic") and not brief.subject:
        out.append("subject")
    if plan == "event":
        try:
            past = date.fromisoformat(brief.event_date) < datetime.now().date()
        except ValueError:
            past = True
        out += ["event_date"] if past else []
    return out


# "Ich eröffne ein Café in Mainz und möchte, dass Eltern davon erfahren": the readers need the first half only
_WISH = re.compile(
    r"(?:,| und)\s+(?:(?:ich|wir)\s+)?(?:möchten?|will|wollen)\b[^.!?]*\b(?:erfahren|erreichen|kennen(?:lernen)?|sehen|hören)\b[.!?]?$"
)


def told(goal: str) -> str:
    """What the goal says about the offer. 'Buntwerk soll bekannter werden.' is meant for ReachPilot, not for the readers."""
    kept = " ".join(_WISH.sub(".", x) for x in _SENTENCE.split(goal.strip()) if x.strip() and not _AIM.search(x))
    return kept if len(kept.split()) >= 4 else goal.strip()


def facts_for(brief: Brief, documents: str) -> str:
    """Only what belongs to this goal: a restaurant's posts must not draw on somebody's CV."""
    own = about_the_offer(documents, f"{brief.goal} {brief.facts}") if documents and brief.use_documents else ""
    when = ""
    if brief.event_date:
        d = date.fromisoformat(brief.event_date)
        when = f"Der Termin ist am {WEEKDAYS[d.weekday()]}, {d.day}. {MONTHS[d.month - 1]} {d.year} ({d:%d.%m.%Y})."
    return "\n".join(x for x in (told(brief.goal), when, brief.facts, own) if x.strip())


def fact_topics(brief: Brief, facts: str) -> list[Topic]:
    """Every fact is a topic of its own: nothing to invent. The goal comes second, where the first offer is planned."""
    goal = told(brief.goal)
    lines = [x.strip(" -•*") for x in facts.splitlines() if len(x.split()) >= 3 and x.strip() != goal]
    lines.insert(1, goal)
    title = [" ".join(x.split()[:9]).rstrip(".,;") + (" …" if len(x.split()) > 9 else "") for x in lines]
    return [Topic(title=t, point=x) for t, x in zip(title, lines, strict=True)]


def find_topics(brief: Brief, facts: str, n: int, llm: LLMProvider, about_us: bool = False) -> list[Topic]:
    """Two sorts: useful topics are found without the facts, otherwise every tip turns into an advert."""
    out: list[Topic] = fact_topics(brief, facts)[:n] if about_us else []
    if about_us and len(out) >= n:
        return out
    system = TOPICS_ABOUT_US if about_us else TOPICS_FOR_THEM
    ask = f"Subject: {brief.goal}\nAudience: {brief.audience}\nAddress the reader as: {brief.address}\nAvoid: {', '.join(brief.avoid) or '-'}"
    ask += f"\nFacts:\n{facts[:5000]}" if about_us else ""
    for _ in range(3):
        extra = "\n\nAlready planned, do not repeat:\n" + "\n".join(f"- {t.title}" for t in out) if out else ""
        for t in llm.complete(system, f"{ask}\n\nSuggest {n} topics.{extra}", Topics).topics:
            fresh = fold(t.title) not in {fold(x.title) for x in out}
            clean = not bad_sentences(f"{t.title}. {t.point}", facts) and not _avoided(t.title + t.point, brief)
            if t.title.strip() and fresh and clean:
                out.append(t)
        if len(out) >= n:
            break
    return out[:n]


def _title(text: str) -> str:
    first = _SENTENCE.split(text)[0].rstrip(":")
    return first if len(first) <= 70 else first[:70].rsplit(" ", 1)[0] + " …"


def _avoided(text: str, brief: Brief) -> bool:
    return any(fold(a) in fold(text) for a in brief.avoid if a.strip())


_HELLO = re.compile(r"^(hallo|hi|liebe[rs]?|sehr geehrte[rs]?|guten tag)\b[^,!.?\n]{0,60}[,!.]\s*", re.I)  # "Hallo Sie," is no greeting
_CAPITAL = re.compile(r"^[a-zäöü]")


def _only_for_them(text: str, questions_only: bool) -> str:
    """Useful posts carry no memories and no advice of their own: both would have to be made up."""
    parts = [x.strip() for x in _SENTENCE.split(text) if x.strip()]
    kept = [x for i, x in enumerate(parts) if (x.endswith("?") or not (questions_only and i)) and not re.search(r"\b(ich|mein\w*)\b", x, re.I)]
    if questions_only:
        questions = [re.sub(r"^[-•*\d.) ]+", "", x) for x in kept if x.endswith("?")]
        intro = [x for x in kept if not x.endswith("?")][:1]
        marked = [f"• {q}" for q in questions[:4]] if len(questions) > 1 else questions
        return "\n".join([*intro, *marked]) if questions else ""
    return " ".join(kept)


def write_post(brief: Brief, topic: Topic, kind: str, platform: str, facts: str, llm: LLMProvider) -> str:
    p = PLATFORMS[platform]
    system = POST_SYSTEM.format(
        platform=platform, style=p.style, words=p.words, kind=FORMATS[kind], voice=brief.voice, tone=brief.tone, address=brief.address
    )
    told = facts
    if brief.event_date and kind == "Einblick":  # one detail per post, otherwise six posts repeat the whole invitation
        told = "\n".join(dict.fromkeys(x for x in (brief.goal, *facts.splitlines()[1:2], topic.point) if x.strip()))
    about = GIVE_FIRST if kind in GIVES else f"Facts about the sender and the offer:\n{told[:5000]}"
    user = f"Audience: {brief.audience}\nTopic: {topic.title}\nMessage: {topic.point}\n\n{about}"
    post = llm.complete(system, user, PostText)
    wrong = bad_sentences(post.text, facts) + clumsy_sentences(post.text, brief.address)
    if wrong or _avoided(post.text, brief):
        listing = "\n- ".join(wrong + [f"(the word) {a}" for a in brief.avoid if fold(a) in fold(post.text)])
        rule = f"Write it again. These sentences are not proven, not wanted or address the reader wrongly (it must be '{brief.address}')"
        post = llm.complete(system, f"{user}\n\n{rule}:\n- {listing}", PostText)
        for sentence in bad_sentences(post.text, facts) + clumsy_sentences(post.text, brief.address):
            post.text = post.text.replace(sentence, "").strip()
        post.text = " ".join(x for x in _SENTENCE.split(post.text) if not _avoided(x, brief)) if _avoided(post.text, brief) else post.text
    post.text = _DATE_TWICE.sub("", post.text)
    if kind not in GIVES:
        post.text = in_the_users_words(post.text, facts)
    if kind in GIVES:
        post.text = _only_for_them(post.text, questions_only=kind == "Checkliste")
    post.text = _CAPITAL.sub(lambda m: m.group(0).upper(), _HELLO.sub("", post.text.strip()))
    post.text = " ".join(x for x in _SENTENCE.split(post.text) if not _LINK.search(x)) if _LINK.search(post.text) else post.text
    if len(post.text.split()) < (6 if platform == "X" else 8):
        raise LLMError("Nach dem Streichen unbelegter Aussagen blieb zu wenig Text übrig.")
    tags = [t for t in post.hashtags if not _avoided(t, brief)]
    return assemble(re.sub(r"[ \t]{2,}", " ", post.text), tags, brief.next_step if kind in WITH_STEP else "", platform)


def plain_facts(brief: Brief, topic: Topic, kind: str, platform: str) -> str:
    """If nothing the model wrote could stay, the user's own sentences are still true and usable."""
    lines = [x.strip(" -•*") for x in brief.facts.splitlines() if len(x.split()) >= 3]
    first = [topic.point] if topic.point in lines else []
    text = " ".join(x if x[-1] in ".!?" else f"{x}." for x in dict.fromkeys(first + lines))
    if not text:
        raise LLMError("Dafür fehlen Fakten. Trage im Formular ein paar Aussagen ein.")
    return assemble(text, [], brief.next_step if kind in WITH_STEP else "", platform)


class Frames:
    """Hands out each ready-made text once per plan."""

    def __init__(self, brief: Brief) -> None:
        self.brief, self.left = brief, {k: frames(get(brief.concept, "audience").plan, k, brief.subject, brief.address) for k in GIVES}
        for texts in self.left.values():
            texts[:] = [x for x in texts if not _avoided(x, brief)]

    def take(self, kind: str) -> str:
        for k in (kind, *GIVES):
            if self.left[k]:
                return self.left[k].pop(0)
        return ""


def from_articles(brief: Brief, fetcher: Fetcher, matcher: Embedder | None = None) -> list[tuple[str, str, str]]:
    """Title, address and passage, the strongest first. Neighbouring posts come from different articles and tell different things."""
    topic = brief.subject or told(brief.goal)
    found = find_articles(brief.articles, topic, fetcher, matcher) if brief.articles.strip() else []
    if brief.page and brief.page not in {a.url.rstrip("/") for a in found}:
        page = fetcher.get(brief.page)
        found += [Article(title=page.heading or topic, url=page.url, passages=own)] if page.ok and (own := passages(page.text, topic, 2)) else []
    wrong = _CASUAL if brief.address == "Sie" else _FORMAL
    good = [[(a.title, a.url, p) for p in a.passages if not wrong.search(p) and not _avoided(p, brief)] for a in found]
    rows = [sorted((x for x in row if x), key=lambda x: -strength(x[2], topic)) for row in zip_longest(*good)]
    fresh, again = [], []
    for item in (x for row in rows for x in row):
        (again if any(alike(item[2], x[2]) for x in fresh) else fresh).append(item)
    return fresh + again


def from_facts(brief: Brief, topics: list[tuple[date, str, Topic]]) -> dict[int, str]:
    """Posts about the sender, put together from the user's own sentences. Number of the post -> text."""
    goal, plan = told(brief.goal), get(brief.concept, "audience").plan
    lines = [x.strip(" -•*") for x in brief.facts.splitlines() if len(x.split()) >= 2]
    if clumsy_sentences(goal, brief.address) or _AIM.search(goal) or (plan == "event") != bool(brief.event_date):
        return {}
    if brief.voice == "wir" and re.search(r"\b(?:ich|mein\w*)\b", goal, re.I):  # the readers would wonder who is speaking
        return {}
    goal = goal if goal[-1:] in ".!?" else f"{goal}."
    lines = [x for x in lines if fold(x).rstrip(".") != fold(goal).rstrip(".")]
    mine = [i for i, (_, kind, _) in enumerate(topics) if kind in ("Einblick", "Angebot", "Aufruf", "Termin")]
    out = {}
    for n, i in enumerate(mine):
        day, kind, _ = topics[i]
        left = (date.fromisoformat(brief.event_date) - day).days if brief.event_date else None
        text = composed(plan, brief.subject, goal, lines, brief.address, n, left, brief.next_step if kind in WITH_STEP else "")
        if text and not _avoided(text, brief):
            out[i] = text
    return out


def with_articles(plan: list[tuple[date, str]], most: int) -> list[tuple[date, str]]:
    """Own knowledge instead of general questions. Every second question stays, and so does what carries the offer."""
    out, questions = [], 0
    for day, kind in plan:
        questions += kind == "Frage"
        keep = kind in WITH_STEP or (kind == "Frage" and questions % 2 == 0) or most == 0
        most -= not keep
        out.append((day, kind if keep else ARTICLE))
    return out


def run_plan(
    session: Session,
    campaign_id: int,
    llm: LLMProvider,
    progress: Callable[[str], None] | None = None,
    fetcher: Fetcher | None = None,
    matcher: Embedder | None = None,
) -> None:
    camp = session.get(Campaign, campaign_id)

    def note(line: str) -> None:
        camp.progress = f"{camp.progress}\n{line}".strip()[-4000:]
        session.add(camp)
        session.commit()
        if progress:
            progress(line)

    camp.status = "running"
    note("Start")
    try:
        brief = Brief.model_validate_json(camp.profile_json)
        documents = "\n\n".join(d.text for d in session.exec(select(Document)))
        plan = slots(brief)
        facts = facts_for(brief, documents)
        done = session.exec(select(Post).where(Post.campaign_id == campaign_id)).all()
        session.commit()  # no open transaction during the slow calls
        if done:
            camp.status = "ready"
            note("Fertig")
            return
        own, asked = [], {}
        if fetcher and (brief.articles.strip() or brief.page):
            note("Ich lese eure Artikel und suche gute Absätze")
            own = from_articles(brief, fetcher, matcher)
            note(f"{len({url for _, url, _ in own})} passende Seiten gelesen, {len(own)} Absätze taugen für Beiträge")
            plan = with_articles(plan, len(own))
        ready = Frames(brief)
        asking = [x for x in own if x[2].endswith("?")]  # a passage that ends with a question makes the better question post
        for i, (_, kind) in enumerate(plan if own else []):
            if kind == "Frage" and asking and len(own) > sum(k == ARTICLE for _, k in plan):
                own.remove(asking[0])
                asked[i] = asking.pop(0)
        given = {i: text for i, (_, kind) in enumerate(plan) if kind in GIVES and i not in asked and (text := ready.take(kind))}
        useful = sum(kind in GIVES for _, kind in plan) - len(given) - len(asked)
        free = find_topics(brief, facts, useful, llm) if useful else []
        about = sum(kind not in (*GIVES, ARTICLE) for _, kind in plan)
        if about and len(from_facts(brief, [(day, kind, Topic(title="", point="")) for day, kind in plan])) == about:
            ours = list(islice(cycle(fact_topics(brief, facts)), about))  # the facts are enough, nobody has to think of more
        else:
            ours = find_topics(brief, facts, about, llm, about_us=True) if about else []
        first = [t for t in ours if t.point == told(brief.goal)]  # the invitation itself opens an event, a vacancy or a call
        if first and plan[0][1] in ("Termin", "Stelle", "Aufruf", "Gesuch", "Profil"):
            ours.remove(first[0])
            ours.insert(0, first[0])
        topics, quoted = [], {}
        for i, (day, kind) in enumerate(plan):
            if kind == ARTICLE or i in asked:
                title, url, passage = asked.get(i) or own.pop(0)
                quoted[len(topics)] = (passage, url)
                topics.append((day, kind, Topic(title=title, point=passage)))
            elif i in given:
                kind = "Checkliste" if "•" in given[i] else "Frage"
                topics.append((day, kind, Topic(title=_title(given[i]), point=given[i])))
            elif source := (free if kind in GIVES else ours):
                topics.append((day, kind, source.pop(0)))
        if not topics:
            raise LLMError("Die KI hat keine Themen gefunden. Beschreibe Ziel und Zielgruppe etwas genauer.")
        note(f"{len(topics)} Themen gefunden")
        by_hand = from_facts(brief, topics)
        for number, (day, kind, topic) in enumerate(topics):
            for platform in brief.platforms:
                post = Post(campaign_id=campaign_id, platform=platform, day=day.isoformat(), kind=kind, topic=topic.title)
                try:
                    try:
                        if number in quoted:
                            passage, url = quoted[number]
                            tags = [brief.subject.title().replace(" ", "")] if len(brief.subject.split()) <= 2 else []
                            post.text = assemble(as_post(passage, brief.address, number), tags, f"Mehr dazu: {url}", platform)
                            session.add(post)
                            note(f"✓ {platform}: {topic.title}")
                            continue
                        if topic.point in given.values():
                            post.text = assemble(topic.point, [], "", platform)
                            session.add(post)
                            note(f"✓ {platform}: {topic.title}")
                            continue
                        if text := by_hand.get(number):
                            post.text = assemble(text, [], "", platform)
                            session.add(post)
                            note(f"✓ {platform}: {topic.title}")
                            continue
                        post.text = write_post(brief, topic, kind, platform, facts, llm)
                    except LLMError:
                        if kind not in GIVES and brief.facts.strip():
                            post.text = plain_facts(brief, topic, kind, platform)
                            session.add(post)
                            note(f"✓ {platform}: {topic.title}")
                            continue
                        if kind != "Checkliste":
                            raise
                        post.kind = "Frage"  # a checklist needs several usable questions, a question post only one
                        post.text = write_post(brief, topic, "Frage", platform, facts, llm)
                except LLMError as e:
                    post.status, post.note = "failed", str(e)
                session.add(post)
                note(f"{'✗' if post.status == 'failed' else '✓'} {platform}: {topic.title}")
        camp.status = "ready"
        note("Fertig")
    except Exception as e:  # never leave a plan stuck in "running"
        session.rollback()
        camp = session.get(Campaign, campaign_id)
        camp.status = "failed"
        note(f"Abgebrochen: {e}")


def to_csv(posts: list[Post]) -> str:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Datum", "Plattform", "Art", "Thema", "Text"])
    for p in posts:
        # a leading = + - @ would be run as a formula by spreadsheet programs
        w.writerow([p.day, p.platform, p.kind, p.topic, f"'{p.text}" if p.text[:1] in "=+-@" else p.text])
    return out.getvalue()


def _ics_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold_line(line: str) -> str:
    """Calendar files allow 75 bytes per line; continuation lines start with a space."""
    out, current = [], ""
    for ch in line:
        if len((current + ch).encode()) > 73:
            out.append(current)
            current = ""
        current += ch
    return "\r\n ".join([*out, current])


def calendar(events: list[dict], now: datetime | None = None) -> str:
    """events: uid, when (DTSTART and DTEND lines), summary and optionally description and location."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ReachPilot//DE"]
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}@reachpilot", f"DTSTAMP:{stamp}", *e["when"], f"SUMMARY:{_ics_text(e['summary'])}"]
        lines += [f"{key.upper()}:{_ics_text(e[key])}" for key in ("description", "location") if e.get(key)]
        lines.append("END:VEVENT")
    return "\r\n".join(_fold_line(x) for x in [*lines, "END:VCALENDAR"]) + "\r\n"


def to_ics(posts: list[Post], now: datetime | None = None) -> str:
    events = []
    for p in posts:
        day = date.fromisoformat(p.day)
        when = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
        events.append({"uid": f"post-{p.campaign_id}-{p.id}", "when": when, "summary": f"{p.platform}: {p.topic}", "description": p.text})
    return calendar(events, now)


def brief_json(brief: Brief) -> str:
    return json.dumps(brief.model_dump(), ensure_ascii=False)
