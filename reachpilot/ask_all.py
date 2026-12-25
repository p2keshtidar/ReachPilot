"""One question to every match: "Haben sie samstags offen?", "Reparieren die auch E-Bikes?" The websites are read and the answer is quoted.

The language model does not write the answer. It only says which line of the website answers the question, and whether that means yes or no.
So a quote can never be invented. Where no line answers, the result is "says nothing", not a guess."""

import json
import logging
import re
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from reachpilot.agent.fit import FILLER, _lines, norm
from reachpilot.agent.research import Reading, read_pages
from reachpilot.embed import Embedder
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import Campaign, Organisation
from reachpilot.pipeline import _candidate
from reachpilot.profile import TargetProfile
from reachpilot.views import campaign_view

log = logging.getLogger(__name__)
router = APIRouter()
MOST, READERS, PAGES, SECONDS = 40, 24, 5, 12.0  # matches, websites at the same time, pages of each, seconds for reading them
SHOWN, KEPT = 14, 3  # lines the model sees, questions kept per match
NEAR = 0.45  # how close a quote has to be that shares no word with the question
CLOSE = 0.33  # below this similarity no line has to do with the question, and the model is not asked

SYSTEM = """You get numbered lines from the website of a business and one question about this business. Which line answers the question?
Rules:
- Use only the lines. Do not use your general knowledge about such businesses.
- "yes" or "no" for a question that starts with a verb ("Haben sie ...", "Gibt es ...", "Kann man ...", "Behandeln sie ..."). A line that names,
  offers or lists exactly the thing asked for means "yes". A closed day or something they do not do means "no".
- "told": the question asks for something else (which, how much, when, who), or the line answers a yes/no question only under a condition.
- If no line answers the question, or the lines are only about something similar: line 0 and "unknown". That is the usual case."""


_LABEL = re.compile(r"(?::|\b(?:mo|di|mi|do|fr|sa|so|(?:mon|diens|donners|frei|sams|sonn)tag|mittwoch|sonnabend)s?\.?)$", re.I)
_OPEN = re.compile(r"\s*(?:was|wie|wo\w*|wann|welche\w*|wer|wen|wem|warum|what|how|when|where|which|who|why)\b", re.I)
_COUNT = re.compile(
    r"\b(?:wie ?viele?|wie lange|wie teuer|wie gro(?:ß|ss)|wann|kosten?|kostet|preise?|how (?:much|many|long|big)|when|price|cost)\b", re.I
)


class Choice(BaseModel):
    line: int = Field(default=0, description="Number of the line that answers the question, 0 if none does.")
    verdict: Literal["yes", "no", "told", "unknown"] = "unknown"


class Answer(BaseModel):
    id: int
    verdict: str = "unknown"  # yes, no, told, unknown; unread if the website could not be opened
    quote: str = ""
    url: str = ""


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=200)


def passages(reading: Reading) -> list[tuple[str, str]]:
    """Every page in pieces of a line or two, each with its address. Short lines are joined: 'Samstag' and '9 bis 13 Uhr' belong together."""
    out: list[tuple[str, str]] = []
    for page in reading.pages:
        held = ""
        for line in _lines(page.text):
            for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\"0-9])", line) if len(line) > 260 else [line]:
                held = f"{held} | {part}" if held else part
                if len(held) >= 60 and not (_LABEL.search(part) and len(held) < 200):  # never cut "Samstag" from its hours
                    out.append((held[:320], page.url))
                    held = ""
        if held:
            out.append((held[:320], page.url))
    return list(dict(reversed(out)).items())[::-1]  # the menu stands on every page, once is enough


def closest(question: str, parts: list[tuple[str, str]], matcher: Embedder | None) -> tuple[list[int], float]:
    """The lines that could answer, in the order of the page, and how close the best one is. Same words count, and same meaning does."""
    stems = {w[:6] for w in norm(question).split() if len(w) > 3 and w not in FILLER and w not in _SMALL}
    value = [0.12 * sum(s in norm(text) for s in stems) for text, _ in parts]
    if matcher:
        try:
            vectors = matcher.embed([f"task: question answering | query: {question}", *(f"title: none | text: {t}" for t, _ in parts)])
            value = [v + float(x) for v, x in zip(value, vectors[1:] @ vectors[0], strict=True)]
        except Exception as e:  # without the small model the words have to do
            log.warning("small model not available: %s", e)
            value = [v * 3 for v in value]
    else:
        value = [v * 3 for v in value]
    best = sorted(range(len(parts)), key=lambda i: -value[i])[:SHOWN]
    return sorted(best), max(value, default=0.0)


_SMALL = set(
    """haben machen bieten gibt kann koennen auch dort einen eine sind wird werden welche wieviel viel ihre euch diese offen they have there does
    offer open with from""".split()
)


def _to_the_point(question: str, quote: str, matcher: Embedder | None) -> bool:
    """A model that wants to please takes 'Partywurst' for a party service. The quote has to share a word that matters, or the meaning."""
    stems = {w[:7] for w in norm(question).split() if len(w) > 3 and w not in FILLER and w not in _SMALL}
    low = norm(quote)
    if not stems or any(s in low for s in stems):
        return True
    try:
        a, b = matcher.embed([f"task: question answering | query: {question}", f"title: none | text: {quote}"])
        return float(a @ b) >= NEAR
    except Exception:  # no small model: only equal words count
        return False


def _short(question: str, quote: str) -> str:
    """Of a long row such as 'Home | Leistungen | Kontakt | Wir sprechen Deutsch' only the piece that matters, with its neighbours."""
    parts = quote.split(" | ")
    if len(parts) <= 3:
        return quote
    stems = {w[:5] for w in norm(question).split() if len(w) > 3 and w not in FILLER and w not in _SMALL}
    best = max(range(len(parts)), key=lambda i: (sum(s in norm(parts[i]) for s in stems), len(parts[i])))
    return " | ".join(parts[max(0, best - (len(parts[best]) < 40)) : best + 2])


def answer(org_id: int, name: str, question: str, reading: Reading, llm: LLMProvider, matcher: Embedder | None) -> Answer:
    parts = passages(reading)[:260]
    if not parts:
        return Answer(id=org_id, verdict="unread")
    shown, best = closest(question, parts, matcher)
    if best < CLOSE:
        return Answer(id=org_id)
    lines = "\n".join(f"{n}. {parts[i][0]}" for n, i in enumerate(shown, 1))
    try:
        choice = llm.complete(SYSTEM, f"Question: {question}\nBusiness: {name}\n\nLines:\n{lines}", Choice)
    except LLMError:
        return Answer(id=org_id)
    if choice.verdict == "unknown" or not 1 <= choice.line <= len(shown):
        return Answer(id=org_id)
    quote, url = parts[shown[choice.line - 1]]
    counted = not _COUNT.search(question) or re.search(r"\d", re.sub(r"\S*(?:https?:|www\.)\S+", " ", quote))  # "how much" needs a number
    if not counted or not _to_the_point(question, quote, matcher):
        return Answer(id=org_id)
    verdict = "told" if _OPEN.match(question) else choice.verdict  # and it cannot be answered with yes, though the model may say so
    return Answer(id=org_id, verdict=verdict, quote=_short(question, quote), url=url)


def ask_all(engine, services, campaign_id: int, question: str) -> Iterator[Answer]:
    """Answers one after the other, as the websites come in. All are read at the same time, and most are known from the search."""
    with Session(engine) as s:
        camp = s.get(Campaign, campaign_id)
        profile = TargetProfile.model_validate_json(camp.profile_json).model_copy(update={"nice_to_have": [question], "mode": "inquiry"})
        listed = [o["id"] for o in campaign_view(s, campaign_id)["organisations"] if not (o["fit"] or {}).get("rejected")][:MOST]
        orgs = [(o.id, o.name, _candidate(s, o)) for i in listed if (o := s.get(Organisation, i))]
        s.rollback()  # no open transaction while websites are read
    until = time.monotonic() + SECONDS
    pool, minds = ThreadPoolExecutor(READERS), ThreadPoolExecutor(2)

    def work(i: int, name: str, cand) -> Answer:
        try:
            if enrich := getattr(services.sources.get(cand.source), "enrich", None):  # a job: its posting says more than any website
                enrich(cand)
            reading = read_pages(cand, profile, services.fetcher, None, PAGES, until)
        except Exception as e:
            log.info("%s not read: %s", name, type(e).__name__)
            reading = Reading()
        return minds.submit(answer, i, name, question, reading, services.llm, services.matcher).result()  # two at a time suit a graphics card

    services.free.clear()  # somebody is waiting: texts in the background can wait
    try:
        for job in as_completed([pool.submit(work, *org) for org in orgs]):
            if job.exception() is None:
                yield job.result()
    finally:
        services.free.set()
        pool.shutdown(wait=False, cancel_futures=True)
        minds.shutdown(wait=False, cancel_futures=True)


def keep(engine, question: str, found: list[Answer]) -> None:
    """The answers stay with the matches, the newest questions first."""
    with Session(engine) as s:
        for a in found:
            org = s.get(Organisation, a.id)
            if org is None or a.verdict in ("unknown", "unread"):
                continue
            raw = json.loads(org.raw_json or "{}")
            old = [x for x in raw.get("asked", []) if x["question"] != question]
            raw["asked"] = [{"question": question, **a.model_dump(exclude={"id"})}, *old][:KEPT]
            org.raw_json = json.dumps(raw, ensure_ascii=False)
            s.add(org)
        s.commit()


@router.post("/api/campaigns/{campaign_id}/ask")
def ask(campaign_id: int, body: Question, request: Request) -> StreamingResponse:
    """One line of JSON for every match, as soon as it is answered."""
    engine, services, question = request.app.state.engine, request.app.state.services, " ".join(body.question.split())
    with Session(engine) as s:
        camp = s.get(Campaign, campaign_id)
        if camp is None or not camp.profile_json or camp.mode == "audience":
            raise HTTPException(404, "Diese Suche gibt es nicht.")

    def lines() -> Iterator[str]:
        found: list[Answer] = []
        try:
            for a in ask_all(engine, services, campaign_id, question):
                found.append(a)
                yield a.model_dump_json() + "\n"
        finally:
            keep(engine, question, found)  # also when the page was closed in the middle

    return StreamingResponse(lines(), media_type="application/x-ndjson")
