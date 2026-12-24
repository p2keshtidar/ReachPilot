"""The trainer: choose a conversation, hold it, look at the review."""

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.models import Campaign, Organisation
from reachpilot.profile import TargetProfile
from reachpilot.train import MOODS, PACE, SCENES, Line, clearer, reply, review, weak
from reachpilot.ui import language, render

router = APIRouter()


def _about(session: Session, org_id: int) -> tuple[Organisation | None, Campaign | None, str]:
    """What the other side may know: who they are and what the caller wants."""
    org = session.get(Organisation, org_id) if org_id else None
    if org is None:
        return None, None, ""
    camp = session.get(Campaign, org.campaign_id)
    wish = TargetProfile.model_validate_json(camp.profile_json).offer_summary if camp.profile_json else camp.description
    raw = json.loads(org.raw_json or "{}")
    about = f"You are {org.name}{f' in {org.city}' if org.city else ''}. "
    if org.title:
        about += f"The job: {org.title}. "
    if raw.get("opening_hours"):
        about += f"Opening hours: {raw['opening_hours']}. "
    return org, camp, about + f"What the caller wants, though you do not know it yet: {wish[:300]}"


@router.get("/train", response_class=HTMLResponse)
def train(request: Request, org: int = 0, session: Session = Depends(get_session)):
    lang = language(request)
    found, camp, _ = _about(session, org)
    interview = bool(camp and camp.mode == "job_application" and not get(camp.concept, camp.mode).from_map)
    chosen = ("interview" if interview else "call") if found else ""
    i = int(lang == "en")
    firm = found.name if found else ("Malerbetrieb Sommer", "Summer Painters")[i]
    data = {
        "org": found.id if found else 0,
        "chosen": chosen,
        "pace": PACE,
        "scenes": {
            s.id: {"title": s.title[i], "face": s.face, "open": {m: t[i].replace("{firm}", firm) for m, t in s.openings.items()}}
            for s in SCENES.values()
        },
        "moods": {k: v[i] for k, v in MOODS.items()},
    }
    return render(request, "train.html", page="train", scenes=SCENES.values(), moods=MOODS, org=found, camp=camp, data=data)


class Talk(BaseModel):
    scene: str
    mood: str = "friendly"
    org: int = 0
    lang: str = "de"
    lines: list[Line] = Field(max_length=60)


def _scene(talk: Talk):
    if talk.scene not in SCENES or talk.mood not in MOODS:
        raise HTTPException(404)
    return SCENES[talk.scene], "en" if talk.lang == "en" else "de"


@router.post("/api/train/line")
def line(talk: Talk, request: Request, session: Session = Depends(get_session)) -> dict:
    scene, lang = _scene(talk)
    if not talk.lines or not talk.lines[-1].me:
        raise HTTPException(422, "Sag zuerst etwas.")
    services = request.app.state.services
    services.free.clear()  # somebody is waiting on the phone: texts in the background can wait
    try:
        return reply(scene, talk.mood, talk.lines, _about(session, talk.org)[2], services.llm, lang).model_dump()
    finally:
        services.free.set()


@router.post("/api/train/review")
def look_back(talk: Talk) -> dict:
    scene, lang = _scene(talk)
    if not any(x.me and x.text.strip() for x in talk.lines):
        raise HTTPException(422, "Sag zuerst etwas.")
    r = review(scene, talk.lines, lang)
    better = [(t, new) for t in weak(talk.lines, lang) if (new := clearer(t, lang))]
    return {"points": r.points, "numbers": r.numbers, "fillers": r.fillers, "better": better}
