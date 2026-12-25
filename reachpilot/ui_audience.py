"""One sentence about an offer or a concern: who could be interested, where they are, what moves them. A click makes a campaign of it:
texts for several places and a search for the spots where these people are, all under one roof."""

import re

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from reachpilot.api import run_in_background
from reachpilot.audience import Audience, Finder, audiences
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.instant import town_in
from reachpilot.models import Campaign, Project
from reachpilot.pipeline import look_again, polish, run_campaign
from reachpilot.profile import TargetProfile
from reachpilot.social import PLATFORMS, Brief
from reachpilot.sources.kinds import INDUSTRY_NAMES
from reachpilot.ui import render

router = APIRouter()
LOCAL = "people-company-vor-ort-sichtbar-werden"  # who hangs up a notice where the audience passes by
MOST_CHOSEN, WEEKS = 3, 3
KIND = "campaign"


def finder(request: Request) -> Finder:
    if not hasattr(request.app.state, "audience"):
        request.app.state.audience = Finder(request.app.state.services.matcher)
    return request.app.state.audience


@router.get("/audience", response_class=HTMLResponse)
def page(request: Request, text: str = "", place: str = "", facts: str = "", missing: bool = False, status: int = 200):
    text, place = " ".join(text.split())[:600], " ".join(place.split())[:80]
    found = finder(request).find(text) if len(text) > 3 else []
    if not place and text and (town := town_in(text)):
        place = town[0]
    extra = {"found": found, "text": text, "place": place, "facts": facts[:3000], "missing": missing, "platforms": PLATFORMS, "all": audiences()}
    return render(request, "audience.html", status, page="start", **extra)


@router.get("/api/audience/near")
def near(request: Request, kind: str, place: str, km: int = 5) -> dict:
    """How many places of a kind there are around a town, counted on the map."""
    source = request.app.state.services.sources.get("openstreetmap")
    if kind not in INDUSTRY_NAMES or source is None or not place.strip():
        raise HTTPException(404)
    profile = TargetProfile(mode="inquiry", offer_summary=kind, industries=[kind], regions=[place.strip()[:80]], radius_km=min(max(km, 1), 25))
    try:
        return {"kind": kind, "many": source.count(profile) if hasattr(source, "count") else len(source.search(profile, 5000))}
    except Exception as e:
        raise HTTPException(502, "Die Karte antwortet gerade nicht.") from e


def _posts(text: str, who: Audience, facts: str, platforms: list[str], step: str) -> Campaign:
    first = text[:1].upper() + text[1:]
    voice = "wir" if re.search(r"\b(?:wir|uns|unser\w*)\b", text, re.I) or not re.search(r"\b(?:ich|mein\w*|mir|mich)\b", text, re.I) else "ich"
    goal = first if first[-1:] in ".!?" else f"{first}."
    brief = Brief(goal=goal, audience=who.name[0], facts=facts, platforms=platforms, voice=voice, address=who.you)
    brief = brief.model_copy(update={"concept": who.goal, "per_week": 1, "weeks": WEEKS, "who": who.id, "next_step": step})
    return Campaign(mode="audience", concept=who.goal, description=f"{who.name[0]}: {first}", profile_json=brief.model_dump_json(), status="running")


def _search(text: str, concept: str, kinds: list[str], place: str, name: str) -> Campaign:
    c = get(concept)
    summary = text[:1].upper() + text[1:]
    profile = TargetProfile(mode=c.mode, concept=c.id, offer_summary=summary, industries=kinds, regions=[place], radius_km=10, max_results=40)
    return Campaign(mode=c.mode, concept=c.id, description=f"{name}: {summary}", profile_json=profile.model_dump_json(), status="running")


def _run(app, searches: list[int], plans: list[int]) -> None:
    """The matches first, they take seconds. Then the posts somebody waits for, and last the finer wording of the letters."""
    with Session(app.state.engine) as s:
        for i in searches:
            run_campaign(s, i, app.state.services)
    for i in plans:
        run_in_background(app, i)
    with Session(app.state.engine) as s:
        for step in (look_again, polish):
            for i in searches:
                if s.get(Campaign, i):  # it may have been deleted meanwhile
                    step(s, i, app.state.services)


@router.post("/audience/start")
async def start(request: Request, tasks: BackgroundTasks, session: Session = Depends(get_session)):
    form = await request.form()
    text = " ".join(str(form.get("text", "")).split())[:600]
    place, facts = " ".join(str(form.get("place", "")).split())[:80], str(form.get("facts", ""))[:3000].strip()
    by_id = {a.id: a for a in audiences()}
    chosen = [by_id[x] for x in form.getlist("who") if x in by_id][:MOST_CHOSEN]
    channels = [p for p in form.getlist("platform") if p in PLATFORMS][:4]
    if not text or not chosen or (not place and any(a.side == "firms" for a in chosen)):
        return page(request, text, place, facts, True, 422)
    step = " ".join(str(form.get("next_step", "")).split())[:200]
    searches, plans = [], []
    crowd = [a for a in chosen if a.side == "people"]
    for a in crowd:
        plans.append(_posts(text, a, facts, channels or [*a.online[:2], "Aushang"], step))
    if crowd and place:
        kinds = list(dict.fromkeys(k for i in range(3) for a in crowd for k in a.places[i : i + 1]))[:4]
        searches.append(_search(text, LOCAL, kinds, place, "Orte für den Aushang"))
    searches += [_search(text, a.goal, a.places, place, a.name[0]) for a in chosen if a.side == "firms"]
    project = Project(kind=KIND, title=f"Kampagne: {text[:60]}{'…' if len(text) > 60 else ''}", place=place)
    session.add(project)
    session.commit()
    session.refresh(project)
    for camp in [*searches, *plans]:
        camp.project_id = project.id
        session.add(camp)
    session.commit()
    tasks.add_task(_run, request.app, [c.id for c in searches], [c.id for c in plans])
    return RedirectResponse(f"/projects/{project.id}", status_code=303, background=tasks)
