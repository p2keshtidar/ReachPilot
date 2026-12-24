"""The model reads all job titles side by side and sorts them, before single postings are read in full.

Seeing titles next to each other works much better than judging one posting alone: on its own, a small model called a
cashier job a match for "AI, data or software", because the user's goal was the only comparison it had."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.profile import KINDS, TargetProfile
from reachpilot.sources.base import Candidate

BATCH = 10  # with 20 titles at once the small model starts to mix them up


class TitleVerdict(BaseModel):
    number: int
    field: str = Field(description="German, 1-3 words: professional field of this title.")
    match: Literal["exact", "related", "different"]


class Triage(BaseModel):
    items: list[TitleVerdict] = Field(default_factory=list, json_schema_extra={"maxItems": BATCH})


TRIAGE_SYSTEM = """You sort job titles for a user. For every numbered title name its professional field, then compare that
field with the wanted fields.
- "exact": the field is one of the wanted fields.
- "related": neighbouring field with much of the same work.
- "different": any other field, even if the employment type, place or company fits."""


class SearchTerms(BaseModel):
    terms: list[str] = Field(
        default_factory=list,
        json_schema_extra={"maxItems": 6},
        description="Up to 6 other common names for the wanted work, 1-2 words each, as written in job titles. No places, no employment types.",
    )


TERMS_SYSTEM = """You improve a job search in Germany. The user wants certain work. Suggest other words that employers use in
job titles for the same work: synonyms, the English or German counterpart, neighbouring specialisations. Prefer the name of
the field ("Softwareentwicklung") to a profession ("Softwareentwickler"). Never leave the wanted field."""


def wanted(profile: TargetProfile) -> str:
    return ", ".join(profile.job_titles or profile.keywords) or profile.offer_summary


def sort_titles(profile: TargetProfile, cands: list[Candidate], llm: LLMProvider) -> None:
    """Sets cand.match. A title the model skipped stays without a verdict and is kept."""
    for start in range(0, len(cands), BATCH):
        batch = cands[start : start + BATCH]
        listing = "\n".join(f"{i}. {c.title or c.name}" for i, c in enumerate(batch, 1))
        try:
            found = llm.complete(TRIAGE_SYSTEM, f"Wanted fields: {wanted(profile)}\n\nTitles:\n{listing}", Triage)
        except LLMError:
            continue
        for item in found.items:
            if 1 <= item.number <= len(batch):
                cand = batch[item.number - 1]
                # a posting that names a must-have deserves to be read, whatever its title says
                cand.match = "related" if item.match == "different" and cand.raw.get("names") else item.match


def suggest_terms(profile: TargetProfile, llm: LLMProvider, good_titles: list[str] | None = None) -> list[str]:
    """New search words. Places, employment types and words already in use are removed in code."""
    seen = "\n".join(f"- {t}" for t in (good_titles or [])[:12]) or "(none yet)"
    user = f"Goal: {profile.offer_summary}\nAlready searched: {wanted(profile)}\nTitles that fit:\n{seen}"
    used = {fold(t) for t in profile.job_titles + profile.keywords + profile.regions}
    places = {w for r in profile.regions for w in fold(r).split() if len(w) > 3}
    out: list[str] = []
    for attempt in (user, f"{user}\n\nEvery word above is already used. Give DIFFERENT words that are not in this list."):
        for term in llm.complete(TERMS_SYSTEM, attempt, SearchTerms).terms:
            words = [w for w in re.sub(r"\(.*?\)", " ", term).replace("/", " ").split() if fold(w)[:7] not in {fold(k)[:7] for k in KINDS}]
            clean = " ".join(words).strip(" ,.-")
            low = fold(clean)
            if clean and len(words) <= 3 and low not in used and not places & set(low.split()):
                used.add(low)
                out.append(clean)
        if out:  # small models sometimes only repeat what is there already
            break
    return out
