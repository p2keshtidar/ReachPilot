"""One sentence about an offer or a concern: who could be interested, where they are, what moves them. A click starts a search for
the places and companies of every chosen group, all under one roof."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from reachpilot.audience import Finder, audiences
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.instant import town_in
from reachpilot.models import Campaign, Project
from reachpilot.pipeline import look_again, polish, run_campaign
from reachpilot.profile import TargetProfile
from reachpilot.sources.kinds import INDUSTRY_NAMES
from reachpilot.ui import render

router = APIRouter()
MOST_CHOSEN = 3
KIND = "campaign"


def finder(request: Request) -> Finder:
    if not hasattr(request.app.state, "audience"):
        request.app.state.audience = Finder(request.app.state.services.matcher)
    return request.app.state.audience


@router.get("/audience", response_class=HTMLResponse)
def page(request: Request, text: str = "", place: str = "", missing: bool = False, status: int = 200):
    text, place = " ".join(text.split())[:600], " ".join(place.split())[:80]
    found = finder(request).find(text) if len(text) > 3 else []
    if not place and text and (town := town_in(text)):
        place = town[0]
    extra = {"found": found, "text": text, "place": place, "missing": missing, "all": audiences()}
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


def _search(text: str, concept: str, kinds: list[str], place: str, name: str) -> Campaign:
    c = get(concept)
    summary = text[:1].upper() + text[1:]
    profile = TargetProfile(mode=c.mode, concept=c.id, offer_summary=summary, industries=kinds, regions=[place], radius_km=10, max_results=40)
    return Campaign(mode=c.mode, concept=c.id, description=f"{name}: {summary}", profile_json=profile.model_dump_json(), status="running")


def _run(app, searches: list[int]) -> None:
    """The matches first, they take seconds, then the finer wording of the letters."""
    with Session(app.state.engine) as s:
        for i in searches:
            run_campaign(s, i, app.state.services)
        for step in (look_again, polish):
            for i in searches:
                if s.get(Campaign, i):  # it may have been deleted meanwhile
                    step(s, i, app.state.services)


@router.post("/audience/start")
async def start(request: Request, tasks: BackgroundTasks, session: Session = Depends(get_session)):
    form = await request.form()
    text, place = " ".join(str(form.get("text", "")).split())[:600], " ".join(str(form.get("place", "")).split())[:80]
    by_id = {a.id: a for a in audiences()}
    chosen = [by_id[x] for x in form.getlist("who") if x in by_id][:MOST_CHOSEN]
    if not text or not chosen or not place:
        return page(request, text, place, True, 422)
    project = Project(kind=KIND, title=f"Kampagne: {text[:60]}{'…' if len(text) > 60 else ''}", place=place)
    session.add(project)
    session.commit()
    session.refresh(project)
    searches = [_search(text, a.goal, a.places, place, a.name[0]) for a in chosen]
    for camp in searches:
        camp.project_id = project.id
        session.add(camp)
    session.commit()
    tasks.add_task(_run, request.app, [c.id for c in searches])
    return RedirectResponse(f"/projects/{project.id}", status_code=303, background=tasks)
