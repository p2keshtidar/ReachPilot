"""The form between a request and its search, read on the server only: the page and the counts beside the choices see the same thing."""

import re
from collections.abc import Mapping

from reachpilot.agent.fit import is_absence
from reachpilot.choices import answered, questions_of
from reachpilot.concepts import TREE, Concept, get
from reachpilot.embed import fold
from reachpilot.pipeline import PLACES
from reachpilot.profile import TargetProfile
from reachpilot.sources.exact import EXACT
from reachpilot.views import SEATS

Given = Mapping[str, list[str]]  # what the browser sends: the name of a field and everything chosen or written there
LISTS = ("job_titles", "industries", "regions", "keywords", "exclusions", "nice_to_have", "roles_to_address")


def items(value: str) -> list[str]:
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,;\n]", value) if x.strip()))


def number(value: str, low: int, high: int, default: int) -> int:
    return min(max(int(value), low), high) if value.strip().isdigit() else default


def filled(before: TargetProfile, given: Given) -> TargetProfile:
    """The profile as the form says it right now. before: as the form was opened."""
    form = {name: values[0] if values else "" for name, values in given.items()}
    where = [x for x in given.get("sources", []) if x in PLACES]
    typed = before.model_copy(
        update={name: items(form[name]) for name in LISTS if name in form}
        | ({"sources": where or ["map"], "small_only": "small_only" in form} if "where" in form else {})
        | {
            "offer_summary": form.get("offer_summary", "").strip(),
            "must_have": [x.strip(" -•") for x in form.get("must_have", "").splitlines() if x.strip(" -•")],
            "employment_type": form.get("employment_type", ""),
            "remote_ok": "remote_ok" in form,
            "use_documents": "use_documents" in form,
            "thorough": "thorough" in form,
            "radius_km": number(form.get("radius_km", ""), 1, 200, before.radius_km),
            "max_results": number(form.get("max_results", ""), 1, 120, before.max_results),
            "max_drafts": number(form.get("max_drafts", ""), 0, 50, before.max_drafts),
            "details": form.get("details", "").strip(),
        }
    )
    return answered(typed, given, before)


def siblings(plan: Concept) -> list[Concept]:
    """The sub-goals of the same goal: 'Restaurant', 'Frühstück und Kaffee' and 'Bar' for a table."""
    goal = plan.id.split("--")[0]
    return [c for c in TREE if c.id.startswith(f"{goal}--")] if plan.base else []


def is_sibling(old: str, new: str) -> bool:
    return new in {old.split("--")[0], *(c.id for c in siblings(get(old)))}


def tally(profile: TargetProfile, own_map) -> dict:
    """The number beside every choice, see OwnMap.tally. Empty without a map on this computer, or as long as the town is missing or unknown."""
    count, elsewhere = getattr(own_map, "tally", None), profile.sources and "map" not in profile.sources
    if not count or elsewhere or not profile.regions or (profile.mode == "job_application" and not profile.from_map):
        return {}
    questions = questions_of(profile.concept, profile.mode)
    kinds = [c.word for q in questions if q.how == "kind" for c in q.choices]
    wishes = [c.word for q in questions if q.how in ("all", "any", "one", "nice") for c in q.choices]
    needs = [n for n in profile.must_have if not is_absence(n) and not SEATS.match(n)]  # hardly any place says how many people fit in
    try:
        out = count(profile.model_copy(update={"must_have": needs}), kinds, wishes)
    except ValueError:  # an unknown town
        return {}
    if not profile.industries:  # nobody is chosen yet, so "the map knows no such place" would be no answer
        out = {k: v for k, v in out.items() if k != "places"}
    others_too = {k for k in kinds if (e := EXACT.get(fold(k))) and not e.alone}  # no bowling lane on the map, but maybe in a restaurant
    return out | {"kinds": {k: n for k, n in out["kinds"].items() if n or k not in others_too}}
