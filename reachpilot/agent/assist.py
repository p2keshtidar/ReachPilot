"""Help with the intake form: the model suggests, code checks, the user decides. Nothing is added without a click."""

from typing import Literal

import httpx
from pydantic import BaseModel, Field, create_model

from reachpilot.agent.triage import suggest_terms
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.profile import KINDS, TargetProfile
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.kinds import INDUSTRY_NAMES, is_known_industry


class Suggestion(BaseModel):
    field: str  # name of the form field
    value: str
    note: str = ""


class Assist(BaseModel):
    suggestions: list[Suggestion] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Skills(BaseModel):
    skills: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": 8}, description="Skills that matter for the wanted work, copied from the documents."
    )


Industry = Literal[tuple(INDUSTRY_NAMES)]
Industries = create_model(
    "Industries", industries=(list[Industry], Field(default_factory=list, json_schema_extra={"maxItems": 5}, description="Best fitting kinds first."))
)

OBVIOUS = {  # words that name the wanted place directly; the small model overlooked them
    "Eventlocation": ("hochzeit", "party", "feier", "location", "veranstaltungsort"),
    "Einzelhandel": ("laeden", "laden", "geschaeft"),
}
ROLE = {
    "job_application": "The user is looking for a job.",
    "sales": "The user SELLS something. Think of businesses that could BUY it, not of competitors.",
    "inquiry": "The user NEEDS something. Think of businesses that could provide it.",
}


def assist(profile: TargetProfile, documents: str, llm: LLMProvider, jobs: BAJobSource | None) -> Assist:
    out = Assist()
    steps = [_job_terms, _skills] if profile.mode == "job_application" else [_industries]
    for step in steps:
        try:
            step(profile, documents, llm, jobs, out)
        except (LLMError, httpx.HTTPError):  # a suggestion that fails is simply missing
            continue
    return out


def _count(jobs: BAJobSource | None, profile: TargetProfile, term: str) -> int | None:
    return jobs.count(profile, term) if jobs else None


def _job_terms(profile: TargetProfile, documents: str, llm: LLMProvider, jobs: BAJobSource | None, out: Assist) -> None:
    for title in profile.job_titles[:4]:
        if _count(jobs, profile, title) == 0:
            out.warnings.append(f"Für „{title}“ gibt es gerade keine Stelle. Nimm ein anderes oder kürzeres Wort.")
    ranked = []
    used = {fold(t) for t in profile.job_titles + profile.regions}
    for term in dict.fromkeys(profile.keywords + suggest_terms(profile, llm)):
        if fold(term) in used or fold(term)[:7] in {fold(k)[:7] for k in KINDS}:
            continue
        n = _count(jobs, profile, term)
        while n == 0 and " " in term:  # "Machine Learning Engineer" finds nothing, "Machine Learning" does
            term = term.rsplit(" ", 1)[0]
            n = _count(jobs, profile, term)
        if n != 0 and fold(term) not in used and len(term) > 1:  # a word without a single posting does not help
            used.add(fold(term))
            ranked.append((n or 0, term))
    for n, term in sorted(ranked, reverse=True):
        out.suggestions.append(Suggestion(field="job_titles", value=term, note="1 Stelle" if n == 1 else f"{n} Stellen" if n else ""))


def _skills(profile: TargetProfile, documents: str, llm: LLMProvider, jobs: BAJobSource | None, out: Assist) -> None:
    if not documents.strip():
        return
    system = "Pick from the user's documents the skills that matter most for the wanted work. Copy them exactly as written, one skill per entry."
    user = f"Wanted work: {profile.offer_summary}\n\nDocuments:\n{documents[:9000]}"
    low, used = fold(documents), {fold(k) for k in profile.keywords + profile.must_have + profile.nice_to_have}
    for skill in llm.complete(system, user, Skills).skills:
        s = skill.strip()
        if s and len(s.split()) <= 3 and fold(s) in low and fold(s) not in used:
            used.add(fold(s))
            out.suggestions.append(Suggestion(field="nice_to_have", value=s, note="aus deinen Unterlagen"))


def _industries(profile: TargetProfile, documents: str, llm: LLMProvider, jobs: BAJobSource | None, out: Assist) -> None:
    for name in profile.industries:
        if not is_known_industry(name):
            out.warnings.append(f"„{name}“ kennt die Karte nicht als Branche. Dann zählt nur das Wort im Namen. Nimm besser einen Vorschlag.")
    used = {fold(i) for i in profile.industries}
    found = llm.complete(ROLE[profile.mode] + " Choose the 3 to 5 best fitting kinds of businesses.", profile.offer_summary, Industries)
    said = fold(profile.offer_summary)
    obvious = [name for name, words in OBVIOUS.items() if any(w in said for w in words)]
    for name in list(dict.fromkeys(obvious + found.industries))[:4]:
        if fold(name) not in used:
            out.suggestions.append(Suggestion(field="industries", value=name))
