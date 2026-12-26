"""JSON API (also used by the web pages)."""

import json
import logging
import threading
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from reachpilot.again import refresh
from reachpilot.agent.assist import Assist, assist
from reachpilot.agent.goals import SecondOpinion
from reachpilot.campaign import run as write_campaign
from reachpilot.concepts import BY_ID
from reachpilot.db import get_session
from reachpilot.instant import instant_profile, town_in
from reachpilot.intake import filled, tally
from reachpilot.intent import find_goals, notice
from reachpilot.models import (
    BlindRating,
    Campaign,
    Contact,
    Document,
    Entry,
    Feedback,
    FitResult,
    Message,
    Organisation,
    Post,
    Research,
    Score,
    Track,
)
from reachpilot.pipeline import PLACES, look_again, polish, rescore_campaign, run_campaign, send_campaign, write_up
from reachpilot.profile import TargetProfile, draft_profile, early_guess
from reachpilot.projects import recognise
from reachpilot.quick import nearest_kind, prepare
from reachpilot.rag import add_document, extract_text
from reachpilot.said import speaker
from reachpilot.send.channels import export_call_list
from reachpilot.send.policy import decide_channel
from reachpilot.social import PLATFORMS, Brief, draft_brief, run_plan, to_csv, to_ics
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.views import campaign_view

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


class CampaignIn(BaseModel):
    mode: Literal["job_application", "sales", "inquiry", "audience"]
    description: str
    csv_text: str = ""
    concept: str = ""


class FeedbackIn(BaseModel):
    label: Literal[0, 1]
    blind: bool = False


class ContactPatch(BaseModel):
    legal_basis: Literal["none", "consent", "existing_customer", "inquiry_request", "job_posting"]


class MessagePatch(BaseModel):
    subject: str | None = None
    body: str | None = None


class GoalIn(BaseModel):
    text: str = Field(max_length=600)


@router.post("/goals")
def goals(data: GoalIn, request: Request) -> dict:
    """Which goals does this sentence mean? Answers in milliseconds, so the start page can ask while somebody is typing."""
    special = notice(data.text)  # somebody in need gets a helpline and nothing else
    big = None if special else recognise(data.text)
    hits = [] if special else find_goals(data.text, meaning=request.app.state.services.meaning)
    found = {"goals": [h.model_dump() for h in hits], "notice": special}
    if not special and (town := town_in(data.text)):
        found["town"] = {"name": town[0], "point": town[1]}  # the start page builds it behind the sentence
    return found | ({"project": {"id": big.id, "title": big.title, "parts": [p.title for p in big.parts]}} if big else {})


@router.post("/goals/think")
def think(data: GoalIn, request: Request) -> dict:
    """The local language model helps when the small model is unsure. Never with a paid provider: people only typed something."""
    services = request.app.state.services
    if not getattr(services.llm, "free", False) or notice(data.text):
        return {"goals": []}
    return {"goals": [h.model_dump() for h in get_second_opinion(request.app).goals(data.text)]}


def get_second_opinion(app) -> SecondOpinion:
    if not hasattr(app.state, "opinion"):
        app.state.opinion = SecondOpinion(app.state.services.llm, app.state.services.meaning)
    return app.state.opinion


def run_in_background(app, campaign_id: int) -> None:
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        if camp.mode == "audience":
            if not camp.profile_json:
                camp.profile_json = draft_brief(camp.description, app.state.services.llm, camp.concept).model_dump_json()
            services = app.state.services
            if json.loads(camp.profile_json).get("who"):
                write_campaign(s, campaign_id, services.llm, lambda: services.free.wait(timeout=600))
                return
            run_plan(s, campaign_id, services.llm, fetcher=services.fetcher, matcher=services.matcher)
            return
        refresh(s, campaign_id, app.state.services.sources)
        run_campaign(s, campaign_id, app.state.services)
        look_again(s, campaign_id, app.state.services)
        polish(s, campaign_id, app.state.services)


def _ask_the_map(app, profile: TargetProfile) -> None:
    try:
        source = app.state.services.sources.get("openstreetmap")
        if hasattr(source, "warm") and (profile.mode != "job_application" or profile.from_map):
            source.warm(profile)
    except Exception as e:
        log.info("map not asked early: %s", e)


def fill_at_once(app, campaign_id: int) -> bool:
    """The form without a language model, if the description is clear enough."""
    services = app.state.services
    if not services.quick:
        return False
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        try:
            is_town = getattr(services.sources.get("openstreetmap"), "is_town", lambda name: True)
            is_district = getattr(services.sources.get("openstreetmap"), "is_district", None)
            profile = instant_profile(camp.description, camp.mode, camp.concept, is_town, is_district)
        except Exception:
            log.exception("instant form failed")
            return False
        if profile is None:
            return False
        camp.profile_json, camp.status = profile.model_dump_json(), "intake"
        s.add(camp)
        s.commit()
    return True


def prepare_in_background(app, campaign_id: int) -> None:
    """The map is the slowest part of many searches: be ready when the user presses the button."""
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        if camp is None or camp.mode == "audience" or not camp.profile_json:
            return
        profile = TargetProfile.model_validate_json(camp.profile_json)
    try:
        prepare(profile, app.state.services)
    except Exception as e:
        log.info("search not prepared: %s", e)


def draft_in_background(app, campaign_id: int) -> None:
    """The language model reads the description. Whatever happens, the user ends up at the form."""
    services = app.state.services
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        mode, text, concept = camp.mode, camp.description, camp.concept
        s.rollback()  # no open transaction during the slow call
        guess = early_guess(text, mode, concept) if services.quick else None
        if guess:
            threading.Thread(target=_ask_the_map, args=(app, guess), daemon=True).start()
        services.free.clear()
        try:
            llm = services.llm
            profile = draft_brief(text, llm, concept) if mode == "audience" else draft_profile(text, mode, llm, concept)
            if mode in ("sales", "inquiry"):
                profile.industries = nearest_kind(profile.industries, text, services.matcher)
        except Exception:
            log.exception("intake draft failed")
            profile = Brief(goal=text, concept=concept) if mode == "audience" else TargetProfile(mode=mode, offer_summary=text, concept=concept)
        finally:
            services.free.set()
        camp.profile_json, camp.status = profile.model_dump_json(), "intake"
        s.add(camp)
        s.commit()
    prepare_in_background(app, campaign_id)


@router.post("/campaigns", status_code=201)
def create_campaign(data: CampaignIn, session: Session = Depends(get_session)) -> dict:
    if not data.description.strip():
        raise HTTPException(422, "Beschreibung fehlt")
    if data.concept and (data.concept not in BY_ID or BY_ID[data.concept].mode != data.mode):
        raise HTTPException(422, "Unbekanntes Vorhaben")
    camp = Campaign(mode=data.mode, description=data.description.strip(), csv_text=data.csv_text, concept=data.concept)
    session.add(camp)
    session.commit()
    session.refresh(camp)
    return {"id": camp.id}


class AssistIn(BaseModel):
    """The form as it is right now, also when half filled."""

    offer_summary: str = ""
    job_titles: list[str] = []
    industries: list[str] = []
    regions: list[str] = []
    must_have: list[str] = []
    nice_to_have: list[str] = []
    keywords: list[str] = []
    employment_type: str = ""
    radius_km: int = 25
    details: str = ""


@router.post("/campaigns/{campaign_id}/assist")
def assist_form(campaign_id: int, data: AssistIn, request: Request, session: Session = Depends(get_session)) -> Assist:
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    profile = TargetProfile(mode=camp.mode, **data.model_dump())
    documents = "\n\n".join(d.text for d in session.exec(select(Document)))
    session.rollback()  # no open transaction during the slow calls
    services = request.app.state.services
    jobs = services.sources.get("arbeitsagentur")
    return assist(profile, documents, services.llm, jobs if isinstance(jobs, BAJobSource) else None)


class PlacesIn(BaseModel):
    industries: list[str] = []
    regions: list[str] = []
    radius_km: int = Field(50, ge=1, le=200)
    small_only: bool = False


@router.post("/campaigns/{campaign_id}/places")
def places(campaign_id: int, data: PlacesIn, request: Request, session: Session = Depends(get_session)) -> dict:
    """How many companies the open data hold for the form as it is. Counted on this computer, so it can follow every change."""
    camp = session.get(Campaign, campaign_id)
    if camp is None or not camp.profile_json:
        raise HTTPException(404)
    profile = TargetProfile.model_validate_json(camp.profile_json).model_copy(update=data.model_dump())
    session.rollback()
    out: dict[str, int | None] = {}
    for key, name in PLACES.items():
        count = getattr(request.app.state.services.sources.get(name), "count", None)
        if key != "map" and count:
            try:
                out[key] = count(profile) if profile.regions else None
            except ValueError:  # an unknown town
                out[key] = 0
    return out


@router.post("/campaigns/{campaign_id}/choices")
async def count_choices(campaign_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    """The number beside every choice of the form, counted on the map of this computer: how many places of a kind there are, how many of those that
    are looked for have a terrace, and how many have everything. The form comes as it stands, nothing is stored."""
    camp, raw = session.get(Campaign, campaign_id), await request.form()
    if camp is None or not camp.profile_json or camp.mode == "audience":
        raise HTTPException(404)
    before = TargetProfile.model_validate_json(camp.profile_json)
    session.rollback()  # no open transaction while the map is read
    now = filled(before, {name: [str(x) for x in raw.getlist(name)] for name in raw})
    return await run_in_threadpool(tally, now, request.app.state.services.sources.get("openstreetmap"))


@router.post("/campaigns/{campaign_id}/run", status_code=202)
def run(campaign_id: int, request: Request, tasks: BackgroundTasks, session: Session = Depends(get_session)) -> dict:
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    if camp.status in ("running", "drafting"):
        raise HTTPException(409, "Läuft bereits")
    camp.status, camp.progress = "running", ""
    camp.batch_approved = False  # new results need a new approval
    session.add(camp)
    session.commit()
    tasks.add_task(run_in_background, request.app, campaign_id)
    return {"status": "running"}


@router.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    """progress is what the page reads, log is what it shows: the same lines in the language of the page."""
    view = campaign_view(session, campaign_id)
    return view | {"log": speaker(request.cookies.get("lang", "de"))(view["progress"])}


@router.get("/campaigns/{campaign_id}/live")
def live_campaign(campaign_id: int, request: Request, since: int = -1, session: Session = Depends(get_session)) -> dict:
    """The moving radar asks here several times a second. Without news the answer is short."""
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404, "Kampagne nicht gefunden")
    own = speaker(request.cookies.get("lang", "de"))
    lines = [x for x in camp.progress.splitlines() if x[:1] not in "✓✗✉"]
    out = {"status": camp.status, "line": own(lines[-1]) if lines else "", "checked": "Prüfung fertig" in camp.progress}
    board = request.app.state.services.live.get(campaign_id)
    if board and board.version != since:
        view = board.view()
        for dot in view["dots"]:
            if dot.get("reason"):
                dot["reason"] = own(dot["reason"])
        out |= view
    return out


class PostPatch(BaseModel):
    text: str | None = None
    day: date | None = None
    status: Literal["draft", "published"] | None = None


def plan_posts(session: Session, campaign_id: int) -> list[Post]:
    return list(session.exec(select(Post).where(Post.campaign_id == campaign_id).order_by(Post.day, Post.id)))


@router.patch("/posts/{post_id}")
def patch_post(post_id: int, data: PostPatch, session: Session = Depends(get_session)) -> dict:
    post = session.get(Post, post_id)
    if post is None:
        raise HTTPException(404)
    limit = PLATFORMS[post.platform].limit
    if data.text is not None:
        if len(data.text) > limit:
            raise HTTPException(422, f"Zu lang für {post.platform}: {len(data.text)} von {limit} Zeichen.")
        post.text = data.text
        if post.status == "failed" and data.text.strip():
            post.status, post.note = "draft", ""
    if data.day is not None:
        post.day = data.day.isoformat()
    if data.status is not None:
        post.status = data.status
    session.add(post)
    session.commit()
    session.refresh(post)
    return post.model_dump()


@router.get("/campaigns/{campaign_id}/posts.csv", response_class=PlainTextResponse)
def posts_csv(campaign_id: int, session: Session = Depends(get_session)) -> PlainTextResponse:
    name = f'attachment; filename="beitragsplan-{campaign_id}.csv"'
    text = "\ufeff" + to_csv(plan_posts(session, campaign_id))  # the mark makes Excel read umlauts correctly
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": name})


@router.get("/campaigns/{campaign_id}/posts.ics", response_class=PlainTextResponse)
def posts_ics(campaign_id: int, session: Session = Depends(get_session)) -> PlainTextResponse:
    name = f'attachment; filename="beitragsplan-{campaign_id}.ics"'
    text = to_ics(plan_posts(session, campaign_id))
    return PlainTextResponse(text, media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": name})


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, session: Session = Depends(get_session)) -> dict:
    """Removes a search with everything found, including all contact data."""
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    if camp.status in ("running", "drafting"):
        raise HTTPException(409, "Die Suche läuft noch. Lösche sie, wenn sie fertig ist.")
    ids = list(session.exec(select(Organisation.id).where(Organisation.campaign_id == campaign_id)))
    for table in (Contact, Research, Score, FitResult, Feedback, BlindRating, Message, Track, Entry):
        for row in session.exec(select(table).where(table.organisation_id.in_(ids))):
            session.delete(row)
    for table in (Post, Organisation):
        for row in session.exec(select(table).where(table.campaign_id == campaign_id)):
            session.delete(row)
    session.delete(camp)
    session.commit()
    return {"deleted": campaign_id}


@router.post("/orgs/{org_id}/feedback")
def feedback(org_id: int, data: FeedbackIn, session: Session = Depends(get_session)) -> dict:
    org = session.get(Organisation, org_id)
    if org is None:
        raise HTTPException(404)
    session.add(Feedback(organisation_id=org_id, label=data.label))
    if data.blind:
        session.add(BlindRating(organisation_id=org_id, label=data.label))
    session.commit()
    return {"learned": rescore_campaign(session, org.campaign_id)}


@router.post("/orgs/{org_id}/draft")
def draft(org_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    org = session.get(Organisation, org_id)
    if org is None:
        raise HTTPException(404)
    if org.source == "find":  # often a private person: nothing about them goes to a language model
        raise HTTPException(409, "Für eigene Funde schreibt die KI keine Texte.")
    write_up(session, org_id, request.app.state.services)
    return {"status": "ok"}


def _recompute_channel(session: Session, org_id: int) -> None:
    org = session.get(Organisation, org_id)
    camp = session.get(Campaign, org.campaign_id)
    msg = session.exec(select(Message).where(Message.organisation_id == org_id)).first()
    if msg and msg.status not in ("sent",):
        contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org_id)))
        new_channel = decide_channel(camp.mode, contacts)
        if msg.status == "blocked" or (new_channel != msg.channel and msg.status == "approved"):
            msg.status, msg.block_reason = "draft", ""  # a different channel needs a fresh approval
        msg.channel = new_channel
        session.add(msg)


@router.patch("/contacts/{contact_id}")
def patch_contact(contact_id: int, data: ContactPatch, session: Session = Depends(get_session)) -> dict:
    c = session.get(Contact, contact_id)
    if c is None:
        raise HTTPException(404)
    c.legal_basis = data.legal_basis
    session.add(c)
    session.commit()
    _recompute_channel(session, c.organisation_id)
    session.commit()
    return c.model_dump()


@router.patch("/messages/{message_id}")
def patch_message(message_id: int, data: MessagePatch, session: Session = Depends(get_session)) -> dict:
    m = session.get(Message, message_id)
    if m is None:
        raise HTTPException(404)
    if m.status == "sent":
        raise HTTPException(409, "Bereits gesendet")
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(m, k, v)
    m.edited = True
    session.add(m)
    session.commit()
    return m.model_dump(mode="json")


@router.post("/messages/{message_id}/approve")
def approve(message_id: int, session: Session = Depends(get_session)) -> dict:
    m = session.get(Message, message_id)
    if m is None:
        raise HTTPException(404)
    if m.status in ("draft", "blocked"):
        m.status = "approved"
        session.add(m)
        session.commit()
    return {"status": m.status}


@router.post("/campaigns/{campaign_id}/approve-batch")
def approve_batch(campaign_id: int, session: Session = Depends(get_session)) -> dict:
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    if camp.mode != "job_application":
        raise HTTPException(400, "Sammelfreigabe gibt es nur für Bewerbungen. Bei Akquise wird jede Nachricht einzeln freigegeben.")
    camp.batch_approved = True
    session.add(camp)
    session.commit()
    return {"batch_approved": True}


@router.post("/campaigns/{campaign_id}/send")
def send(campaign_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    if session.get(Campaign, campaign_id) is None:
        raise HTTPException(404)
    return send_campaign(session, campaign_id, request.app.state.services)


@router.get("/campaigns/{campaign_id}/calls.csv", response_class=PlainTextResponse)
def calls_csv(campaign_id: int, session: Session = Depends(get_session)) -> PlainTextResponse:
    view = campaign_view(session, campaign_id)
    rows = []
    for o in view["organisations"]:
        phones = [c["value"] for c in o["contacts"] if c["kind"] == "phone"]
        if phones:
            rows.append({"name": o["name"], "phone": phones[0], "website": o["website"], "call_script": (o["message"] or {}).get("call_script", "")})
    return PlainTextResponse(
        export_call_list(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="anrufliste-{campaign_id}.csv"'},
    )


@router.post("/documents", status_code=201)
async def upload_document(request: Request, file: UploadFile = File(...), attach: bool = False, session: Session = Depends(get_session)) -> dict:
    data = await file.read()
    name = Path(file.filename or "dokument.txt").name
    try:
        text = extract_text(name, data)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    folder = Path(request.app.state.settings.data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    doc = add_document(session, name, text, request.app.state.services.embedder)
    doc.path, doc.attach = str(path), attach
    session.add(doc)
    session.commit()
    return {"id": doc.id, "name": doc.name, "chars": len(text)}


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, session: Session = Depends(get_session)) -> dict:
    from reachpilot.models import Chunk

    doc = session.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404)
    for c in session.exec(select(Chunk).where(Chunk.document_id == doc_id)):
        session.delete(c)
    path = Path(doc.path) if doc.path else None
    session.delete(doc)
    session.commit()
    if path and session.exec(select(Document).where(Document.path == str(path))).first() is None:
        path.unlink(missing_ok=True)  # "delete" must also remove the original file
    return {"deleted": doc_id}
