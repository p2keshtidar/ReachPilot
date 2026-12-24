"""Turn the user's free-text description into a structured target profile."""

import logging
import re

from pydantic import BaseModel, Field

from reachpilot.concepts import get
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import MODES


class TargetProfile(BaseModel):
    mode: str = "sales"
    offer_summary: str = Field(description="One sentence: what the user offers or asks for.")
    keywords: list[str] = Field(
        default_factory=list, description="Topics and skills from the description to search for, 1-2 words each, most important first."
    )
    industries: list[str] = Field(
        default_factory=list, description="Kinds of organisations to contact, e.g. 'Restaurant', 'Hotel', 'Software'. Never the user's own product."
    )
    regions: list[str] = Field(default_factory=list, description="Cities or regions, e.g. 'Frankfurt am Main'.")
    radius_km: int = 50
    company_size: str | None = Field(default=None, description="e.g. '10-200 Mitarbeitende' or null")
    signals: list[str] = Field(default_factory=list, description="Signals of a good fit, e.g. 'stellt ein'.")
    roles_to_address: list[str] = Field(default_factory=list, description="Who to address, e.g. 'Inhaber'.")
    job_titles: list[str] = Field(
        default_factory=list,
        description="Only for job applications: 2 to 4 short search phrases for the wanted field, e.g. 'Datenanalyse', 'Softwareentwicklung'.",
    )
    exclusions: list[str] = Field(default_factory=list, description="Single words for what the user does not want: 'kein Vertrieb' gives 'Vertrieb'.")
    employment_type: str = Field(default="", description="Only for job applications, e.g. Werkstudent, Praktikum, Vollzeit, Teilzeit.")
    remote_ok: bool = Field(default=False, description="Only for job applications: true if the description accepts remote work.")
    must_have: list[str] = Field(
        default_factory=list,
        description="Requirements the user stated ('muss', 'ohne', 'maximal', ...), one per entry, in German, close to the user's words.",
    )
    nice_to_have: list[str] = Field(default_factory=list, description="Wishes that are not strictly required.")
    details: str = Field(default="", description="Leave empty.")
    max_results: int = Field(default=30, description="Leave at 30.")
    max_drafts: int = Field(default=30, description="Leave at 30.")
    concept: str = Field(default="", description="Leave empty.")
    use_documents: bool = Field(default=True, description="Leave true.")

    @property
    def from_map(self) -> bool:
        return get(self.concept, self.mode).from_map

    def criteria(self) -> list[str]:
        """Everything a match has to fulfil, in a fixed order. Region is checked by the sources, not by the model."""
        kind = [f"Anstellungsart: {self.employment_type}"] if self.mode == "job_application" and self.employment_type and not self.from_map else []
        return kind + [m for m in self.must_have if m.strip()]

    def as_text(self) -> str:
        parts = [self.offer_summary, " ".join(self.keywords), " ".join(self.industries), " ".join(self.job_titles)]
        return " ".join(p for p in parts if p)


SYSTEM = """You help people reach the right organisations. Read the user's description and fill the
target profile. Be concrete and conservative: only use what the description says or clearly implies.
Write keywords, industries and job titles in the language of the description. Regions are city names.
Mode meanings: job_application = the user looks for a job and wants to apply; sales = the user sells a
product or service; inquiry = the user asks organisations for something (a quote, a cooperation, a venue)."""


def build_profile(description: str, mode: str, llm: LLMProvider) -> TargetProfile:
    if not description.strip():
        raise ValueError("Bitte beschreibe, was du anbietest oder suchst.")
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}")
    profile = llm.complete(SYSTEM, f"Mode: {mode}\n\nDescription:\n{description.strip()}", TargetProfile)
    return profile.model_copy(update={"mode": mode})


KINDS = ("Werkstudent", "Praktikum", "Praktikant", "Ausbildung", "Vollzeit", "Teilzeit", "Minijob", "Studentenjob")


DEFAULT_RADIUS = {"job_application": 25, "sales": 10, "inquiry": 25}


def strip_kind(title: str) -> str:
    """'Marketing-Praktikant' gives 'Marketing': the employment type is searched separately."""
    words = [w for w in re.split(r"[\s\-]+", title) if w and fold(w)[:7] not in {fold(k)[:7] for k in KINDS}]
    return title.strip() if len(words) == len(re.split(r"[\s\-]+", title.strip())) else " ".join(words)


def grounded(text: str, source: str) -> bool:
    """Most words of a requirement must come from the user (compared by word stem)."""
    words = [w[:5] for w in re.findall(r"[a-z0-9+#]+", fold(text)) if len(w) > 3 or w.isdigit()] or re.findall(r"[a-z0-9+#]+", fold(text))
    return bool(words) and sum(w in fold(source) for w in words) / len(words) >= 0.5


def _only_repeats(criterion: str, known: list[str]) -> bool:
    """'Café in Darmstadt' is no criterion: kind and place are searched for anyway."""
    stems = {w[:4] for x in known for w in re.findall(r"[a-z0-9]+", fold(x))}
    words = [w for w in re.findall(r"[a-z0-9]+", fold(criterion)) if len(w) > 3]
    return bool(words) and all(w[:4] in stems for w in words)


_DEMANDS = re.compile(
    r"\b(muss|muessen|nur|ohne|kein\w*|mindestens|hoechstens|maximal|pflicht|unbedingt|wichtig|ideal\w*|bis|ab|mit|must|without)\b|\d"
)


def _addressed(low: str) -> list[str]:
    """Kinds of businesses named as a target: 'bei Schreinereien', 'an Restaurants'. 'Unsere Bäckerei' is the user's own."""
    from reachpilot.sources.osm import INDUSTRY_NAMES  # the map source itself needs the profile

    after = " ".join(m[1] for m in re.finditer(r"\b(?:bei|an|suchen?|erreichen|anschreiben)\s+((?:\w+\s*){1,2})", low))
    return [name for name in INDUSTRY_NAMES if len(name) > 4 and re.search(rf"\b{re.escape(fold(name)[:7])}", after)]


def _places(guessed: list[str], description: str, usual: list[str]) -> list[str]:
    """Kinds of businesses the user named win; otherwise the usual ones for this concept."""
    low = fold(description)
    named = _addressed(low) or [g for g in guessed if fold(g)[:6] in low] or [u for u in usual if fold(u)[:5] in low]
    return (named or usual) if usual else guessed


def draft_profile(description: str, mode: str, llm: LLMProvider, concept: str = "") -> TargetProfile:
    """First guess for the intake form. The user corrects and completes it before any search."""
    try:
        profile = build_profile(description, mode, llm)
    except LLMError as e:
        logging.getLogger(__name__).warning("profile draft failed: %s", e)
        plan = get(concept, mode)
        known = {"industries": plan.industries, "must_have": plan.must, "nice_to_have": plan.nice, "exclusions": plan.no}
        return TargetProfile(mode=mode, offer_summary=description.strip(), concept=concept, **known)
    low = fold(description)
    # a guessed place would silently search in the wrong city: keep only places the user wrote
    said = set(re.findall(r"[a-z]+", low))
    regions = [r for r in profile.regions if r[:1].isupper() and (re.findall(r"[a-z]+", fold(r)) or [""])[0] in said]
    exclusions = [x for x in profile.exclusions if fold(x)[:6] in low]  # "no freelancers" was invented, not asked for
    searched = [*profile.regions, *profile.industries, *get(concept, mode).industries]
    # "Ich bin gelernte Tischlerin" is no demand on the businesses: without a demanding word nothing is a must
    must = [m for m in profile.must_have if _DEMANDS.search(low) and grounded(m, low) and not _only_repeats(m, searched)]
    known = ("Werkstudent", "Praktikum", "Ausbildung", "Vollzeit", "Teilzeit", "Minijob")
    kind = next((k for k in known if fold(k)[:7] in low), "") if mode == "job_application" else ""
    radius = profile.radius_km if "km" in low or "umkreis" in low else get(concept, mode).radius or DEFAULT_RADIUS[mode]
    titles = [strip_kind(t) for t in profile.job_titles] if mode == "job_application" else []
    titles = list(dict.fromkeys(t for t in titles if t))
    goal = description.strip() if len(description) <= 600 else profile.offer_summary  # the user's own words lose nothing
    return profile.model_copy(
        update={
            "offer_summary": goal,
            "job_titles": titles,
            "regions": regions,
            "exclusions": list(dict.fromkeys([*exclusions, *get(concept, mode).no])),
            "nice_to_have": list(dict.fromkeys([*profile.nice_to_have, *get(concept, mode).nice])),
            "must_have": list(dict.fromkeys([*must, *get(concept, mode).must])),
            "employment_type": kind or get(concept, mode).employment,
            "radius_km": radius,
            "details": "",
            "concept": concept,
            "use_documents": mode == "job_application",  # for anything else they may belong to another project
            "industries": _places(profile.industries, description, get(concept, mode).industries),
            "max_results": 15,
            "max_drafts": 5,
        }
    )


def missing_fields(profile: TargetProfile, has_csv: bool = False) -> list[str]:
    """Fields without which a search cannot be precise. The search does not start while one of them is empty."""
    out = []
    if not profile.offer_summary.strip():
        out.append("offer_summary")
    if profile.mode == "job_application" and not profile.from_map:
        if not profile.job_titles:
            out.append("job_titles")
        if not profile.regions and not profile.remote_ok:
            out.append("regions")
    elif not has_csv:
        out += [f for f in ("industries", "regions") if not getattr(profile, f)]
    return out
