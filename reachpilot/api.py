"""JSON API (also used by the web pages)."""

import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from reachpilot.agent.assist import Assist, assist
from reachpilot.concepts import BY_ID
from reachpilot.db import get_session
from reachpilot.models import BlindRating, Campaign, Contact, Document, Feedback, FitResult, Message, Organisation, Post, Research, Score, Track
from reachpilot.pipeline import rescore_campaign, run_campaign, send_campaign, write_up
from reachpilot.profile import TargetProfile, draft_profile
from reachpilot.rag import add_document, extract_text
from reachpilot.send.channels import export_call_list
from reachpilot.send.policy import decide_channel
from reachpilot.social import PLATFORMS, Brief, draft_brief, run_plan, to_csv, to_ics
from reachpilot.sources.ba_jobs import BAJobSource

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


def run_in_background(app, campaign_id: int) -> None:
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        if camp.mode == "audience":
            if not camp.profile_json:
                camp.profile_json = draft_brief(camp.description, app.state.services.llm, camp.concept).model_dump_json()
            run_plan(s, campaign_id, app.state.services.llm)
            return
        run_campaign(s, campaign_id, app.state.services)


def draft_in_background(app, campaign_id: int) -> None:
    """Prepare the intake form. Whatever happens, the user ends up at the form."""
    with Session(app.state.engine) as s:
        camp = s.get(Campaign, campaign_id)
        mode, text, concept = camp.mode, camp.description, camp.concept
        s.rollback()  # no open transaction during the slow call
        try:
            llm = app.state.services.llm
            profile = draft_brief(text, llm, concept) if mode == "audience" else draft_profile(text, mode, llm, concept)
        except Exception:
            log.exception("intake draft failed")
            profile = Brief(goal=text, concept=concept) if mode == "audience" else TargetProfile(mode=mode, offer_summary=text, concept=concept)
        camp.profile_json, camp.status = profile.model_dump_json(), "intake"
        s.add(camp)
        s.commit()


def campaign_view(session: Session, campaign_id: int) -> dict:
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404, "Kampagne nicht gefunden")
    orgs = []
    tracked = session.exec(select(Track).join(Organisation, Organisation.id == Track.organisation_id).where(Organisation.campaign_id == campaign_id))
    tracks = {t.organisation_id: t.state for t in tracked}
    for org in session.exec(select(Organisation).where(Organisation.campaign_id == campaign_id)):
        score = session.exec(select(Score).where(Score.organisation_id == org.id)).first()
        res = session.exec(select(Research).where(Research.organisation_id == org.id)).first()
        msg = session.exec(select(Message).where(Message.organisation_id == org.id)).first()
        fit = session.exec(select(FitResult).where(FitResult.organisation_id == org.id)).first()
        fb = session.exec(select(Feedback).where(Feedback.organisation_id == org.id).order_by(Feedback.id.desc())).first()
        orgs.append(
            {
                "id": org.id,
                "name": org.name,
                "city": org.city,
                "website": org.website,
                "title": org.title,
                "source": org.source,
                "source_url": org.source_url,
                "score": round(score.value, 4) if score else 0.0,
                "reasons": json.loads(score.reasons_json) if score else [],
                "fit": json.loads(fit.data_json) if fit and fit.data_json else None,
                "track": tracks.get(org.id, "open"),
                "research_status": res.status if res else None,
                "research_reason": res.reason if res else "",
                "facts": json.loads(res.facts_json) if res else {},
                "research_sources": json.loads(res.sources_json) if res else [],
                "contacts": [c.model_dump() for c in session.exec(select(Contact).where(Contact.organisation_id == org.id))],
                "message": msg.model_dump(mode="json") if msg else None,
                "feedback": fb.label if fb else None,
            }
        )
    orgs.sort(key=lambda o: o["score"], reverse=True)
    return {**camp.model_dump(mode="json", exclude={"csv_text"}), "profile": json.loads(camp.profile_json or "{}"), "organisations": orgs}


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
def get_campaign(campaign_id: int, session: Session = Depends(get_session)) -> dict:
    return campaign_view(session, campaign_id)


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


class TrackIn(BaseModel):
    state: Literal["open", "contacted", "answered", "won", "lost"]


@router.put("/orgs/{org_id}/track")
def track(org_id: int, data: TrackIn, session: Session = Depends(get_session)) -> dict:
    if session.get(Organisation, org_id) is None:
        raise HTTPException(404)
    row = session.exec(select(Track).where(Track.organisation_id == org_id)).first() or Track(organisation_id=org_id)
    row.state, row.updated_at = data.state, datetime.now(UTC)
    session.add(row)
    session.commit()
    return {"state": data.state}


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, session: Session = Depends(get_session)) -> dict:
    """Removes a search with everything found, including all contact data."""
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    if camp.status in ("running", "drafting"):
        raise HTTPException(409, "Die Suche läuft noch. Lösche sie, wenn sie fertig ist.")
    ids = list(session.exec(select(Organisation.id).where(Organisation.campaign_id == campaign_id)))
    for table in (Contact, Research, Score, FitResult, Feedback, BlindRating, Message, Track):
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
    if session.get(Organisation, org_id) is None:
        raise HTTPException(404)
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
