"""Pages for undertakings with several searches."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from reachpilot.api import delete_campaign
from reachpilot.db import get_session
from reachpilot.instant import places_in
from reachpilot.models import Campaign, Document, Project
from reachpilot.pipeline import look_again, polish, search_in_turn
from reachpilot.projects import begin, kinds, overview, recognise
from reachpilot.quotes import group_size
from reachpilot.ui import render

router = APIRouter()
api = APIRouter(prefix="/api")


def _find(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Dieses Vorhaben gibt es nicht mehr.")
    return project


@router.get("/projects/new", response_class=HTMLResponse)
def new_project(request: Request, kind: str = "", text: str = "", status: int = 200, place: str = "", missing: bool = False):
    found = kinds().get(kind) or recognise(text)
    if found is None:
        return render(request, "projects.html", page="start", kinds=list(kinds().values()))
    place = place or next(iter(places_in(text)), "")
    return render(request, "project_new.html", status, page="start", k=found, place=place, people=group_size(text) or "", missing=missing)


@router.post("/projects")
async def start_project(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    kind, place = kinds().get(str(form.get("kind"))), " ".join(str(form.get("place", "")).split())[:80]
    if kind is None:
        raise HTTPException(404)
    chosen = [int(x) for x in form.getlist("part") if str(x).isdigit() and int(x) < len(kind.parts)]
    if not place or not chosen:
        return new_project(request, kind.id, status=422, place=place, missing=True)
    number = lambda key, usual: int(form[key]) if str(form.get(key, "")).isdigit() else usual  # noqa: E731
    km, when = min(max(number("km", 25), 1), 200), " ".join(str(form.get("when", "")).split())[:60]
    docs = session.exec(select(Document)).first() is not None and "documents" in form
    project = begin(session, kind, chosen, place, km, min(number("people", 0), 5000), when, docs)
    return RedirectResponse(f"/projects/{project.id}", status_code=303, background=BackgroundTask(_run, request.app, project.id))


def _run(app, project_id: int) -> None:
    """One search after the other: the map allows one question a second. The language model comes last, when all matches are there."""
    with Session(app.state.engine) as s:
        ids = list(s.exec(select(Campaign.id).where(Campaign.project_id == project_id, Campaign.status == "running").order_by(Campaign.id)))
        for i in ids:
            search_in_turn(s, i, app)
        for step in (look_again, polish):
            for i in ids:
                if s.get(Campaign, i):  # it may have been deleted meanwhile
                    step(s, i, app.state.services)


@router.get("/projects/{project_id}", response_class=HTMLResponse)
def project_page(project_id: int, request: Request, session: Session = Depends(get_session)):
    project = _find(session, project_id)
    return render(request, "project.html", page="start", p=project, kind=kinds().get(project.kind), **overview(session, project))


@api.get("/projects/{project_id}")
def project_state(project_id: int, session: Session = Depends(get_session)) -> dict:
    return overview(session, _find(session, project_id))


@api.delete("/projects/{project_id}")
def delete_project(project_id: int, session: Session = Depends(get_session)) -> dict:
    project = _find(session, project_id)
    for i in list(session.exec(select(Campaign.id).where(Campaign.project_id == project_id))):
        delete_campaign(i, session)
    session.delete(project)
    session.commit()
    return {"deleted": project_id}
