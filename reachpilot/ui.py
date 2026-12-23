"""Server-rendered pages."""

import json
import random
import re
from datetime import date
from itertools import groupby
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from reachpilot.api import campaign_view, draft_in_background, plan_posts, run_in_background
from reachpilot.concepts import ALL, BY_ID, get
from reachpilot.db import get_session
from reachpilot.i18n import translator
from reachpilot.models import MODES, TRACK_STATES, BlindRating, Campaign, Document, Organisation
from reachpilot.profile import TargetProfile, missing_fields
from reachpilot.rag import add_document, extract_text
from reachpilot.services import user_agent
from reachpilot.social import MAX_POSTS, PLATFORMS, TONES, Brief, missing
from reachpilot.sources.base import Candidate

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def safe_url(value: str | None) -> str:
    """Only http(s) links reach an href; anything else (javascript:, data:) becomes a harmless '#'."""
    v = (value or "").strip()
    return v if v.lower().startswith(("http://", "https://")) else "#"


templates.env.filters["safe_url"] = safe_url
router = APIRouter()


def render(request: Request, name: str, status: int = 200, **ctx) -> HTMLResponse:
    lang = request.query_params.get("lang") or request.cookies.get("lang") or "de"
    lang = "en" if lang == "en" else "de"
    resp = templates.TemplateResponse(request, name, {"lang": lang, "t": translator(lang), **ctx}, status_code=status)
    if request.query_params.get("lang"):
        resp.set_cookie("lang", lang, max_age=3600 * 24 * 365, samesite="lax")
    return resp


def _index(request: Request, session: Session, status: int = 200, error: str = "", form: dict | None = None):
    campaigns = session.exec(select(Campaign).order_by(Campaign.id.desc()).limit(20)).all()
    form = form or {"concept": request.query_params.get("concept", ""), "description": ""}
    door = BY_ID[form["concept"]].door if form["concept"] in BY_ID else ""
    listed = [(c, get(c.concept, c.mode)) for c in campaigns]
    return render(request, "index.html", status, page="start", campaigns=listed, concepts=ALL, error=error, form=form, door=door)


@router.get("/", response_class=HTMLResponse)
def index(request: Request, session: Session = Depends(get_session)):
    return _index(request, session)


@router.post("/campaigns")
async def create(
    request: Request,
    mode: str = Form("sales"),
    concept: str = Form(""),
    description: str = Form(""),
    csv: UploadFile | None = File(None),
    session: Session = Depends(get_session),
):
    if concept in BY_ID:
        mode = BY_ID[concept].mode
    if mode not in MODES or not description.strip():
        chosen = {"concept": get(concept, mode).id, "description": description}
        return _index(request, session, 422, "Beschreibe bitte kurz, was du anbietest oder suchst.", chosen)
    concept = get(concept, mode).id
    csv_text = ""
    if csv is not None and csv.filename:
        csv_text = (await csv.read()).decode("utf-8-sig", errors="replace")
    camp = Campaign(mode=mode, concept=concept, description=description.strip(), csv_text=csv_text, status="drafting")
    session.add(camp)
    session.commit()
    session.refresh(camp)
    from starlette.background import BackgroundTask

    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(draft_in_background, request.app, camp.id))


@router.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
def campaign(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    camp = session.get(Campaign, campaign_id)
    if camp and camp.mode == "audience":
        return _audience_page(request, session, camp)
    view = campaign_view(session, campaign_id)
    if view["status"] == "intake":
        return _intake(request, session, session.get(Campaign, campaign_id))
    return render(request, "campaign.html", c=view, page="campaign", tracks=TRACK_STATES, step=2, **_look(camp))


def _look(camp: Campaign) -> dict:
    concept = get(camp.concept, camp.mode)
    return {"k": concept, "door": concept.door}


def _intake(request: Request, session: Session, camp: Campaign, profile: TargetProfile | None = None, answers: dict | None = None, status: int = 200):
    profile = profile or TargetProfile.model_validate_json(camp.profile_json)
    return render(
        request,
        "intake.html",
        status,
        page="campaign",
        step=1,
        **_look(camp),
        c=camp,
        p=profile,
        questions=get(camp.concept, camp.mode).questions,
        has_docs=session.exec(select(Document)).first() is not None,
        answers=answers or {},
        missing=missing_fields(profile, bool(camp.csv_text)),
        tried=status != 200,
    )


def _items(value: str) -> list[str]:
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,;\n]", value) if x.strip()))


def _number(value: str, low: int, high: int, default: int) -> int:
    return min(max(int(value), low), high) if value.strip().isdigit() else default


def _audience_page(request: Request, session: Session, camp: Campaign, brief: Brief | None = None, status: int = 200):
    brief = brief or (Brief.model_validate_json(camp.profile_json) if camp.profile_json else Brief(goal=camp.description))
    if camp.status == "intake":
        has_docs = session.exec(select(Document)).first() is not None
        extra = {"missing": missing(brief), "tried": status != 200, "platforms": PLATFORMS, "tones": TONES, "has_docs": has_docs, "most": MAX_POSTS}
        return render(request, "brief.html", status, page="campaign", c=camp, b=brief, step=1, **extra, **_look(camp))
    posts = plan_posts(session, camp.id)
    days = [(date.fromisoformat(d), list(group)) for d, group in groupby(posts, key=lambda p: p.day)]
    return render(request, "plan.html", page="campaign", c=camp, b=brief, days=days, count=len(posts), platforms=PLATFORMS, step=2, **_look(camp))


def _start_audience(request: Request, session: Session, camp: Campaign, form: dict[str, str], platforms: list[str]):
    old = Brief.model_validate_json(camp.profile_json)
    brief = old.model_copy(
        update={k: form.get(k, "").strip() for k in ("goal", "subject", "audience", "facts", "next_step")}
        | {
            "platforms": [p for p in PLATFORMS if p in platforms],
            "tone": form.get("tone") if form.get("tone") in TONES else old.tone,
            "voice": "wir" if form.get("voice") == "wir" else "ich",
            "address": "du" if form.get("address") == "du" else "Sie",
            "avoid": _items(form.get("avoid", "")),
            "use_documents": "use_documents" in form,
            "per_week": _number(form.get("per_week", ""), 1, 5, old.per_week),
            "weeks": _number(form.get("weeks", ""), 1, 8, old.weeks),
            "start": form.get("start", ""),
            "event_date": form.get("event_date", "") if old.concept == "event" else "",
        }
    )
    if missing(brief):
        return _audience_page(request, session, camp, brief, 422)
    camp.profile_json, camp.status, camp.progress = brief.model_dump_json(), "running", ""
    session.add(camp)
    session.commit()
    from starlette.background import BackgroundTask

    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(run_in_background, request.app, camp.id))


@router.post("/campaigns/{campaign_id}/switch")
def switch(campaign_id: int, request: Request, to: str = Form(...), session: Session = Depends(get_session)):
    """The same goal on the other way: from research to social media and back."""
    old = session.get(Campaign, campaign_id)
    if old is None or to not in ("audience", "sales", "inquiry") or to == old.mode:
        raise HTTPException(404)
    camp = Campaign(mode=to, concept=get("", to).id, description=old.description, status="drafting")
    session.add(camp)
    session.commit()
    session.refresh(camp)
    from starlette.background import BackgroundTask

    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(draft_in_background, request.app, camp.id))


@router.post("/campaigns/{campaign_id}/start")
async def start(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    if camp.status != "intake":
        raise HTTPException(409, "Diese Suche wurde schon gestartet.")
    raw = await request.form()
    form = {k: str(v) for k, v in raw.items()}
    if camp.mode == "audience":
        return _start_audience(request, session, camp, form, [str(p) for p in raw.getlist("platforms")])
    old = TargetProfile.model_validate_json(camp.profile_json)
    answers = {k: v.strip() for k, v in form.items() if k.startswith("answer_") and v.strip()}
    questions = get(camp.concept, camp.mode).questions
    details = [f"{q} {answers[f'answer_{i}']}" for i, q in enumerate(questions) if f"answer_{i}" in answers]
    if form.get("details", "").strip():
        details.append(form["details"].strip())
    lists = ("job_titles", "industries", "regions", "keywords", "exclusions", "nice_to_have", "roles_to_address")
    profile = old.model_copy(
        update={k: _items(form[k]) for k in lists if k in form}
        | {
            "offer_summary": form.get("offer_summary", "").strip(),
            "must_have": [x.strip(" -•") for x in form.get("must_have", "").splitlines() if x.strip(" -•")],
            "employment_type": form.get("employment_type", ""),
            "remote_ok": "remote_ok" in form,
            "use_documents": "use_documents" in form,
            "radius_km": _number(form.get("radius_km", ""), 1, 200, old.radius_km),
            "max_results": _number(form.get("max_results", ""), 1, 50, old.max_results),
            "max_drafts": _number(form.get("max_drafts", ""), 0, 50, old.max_drafts),
            "details": "\n".join(details),
        }
    )
    if missing_fields(profile, bool(camp.csv_text)):
        shown = profile.model_copy(update={"details": form.get("details", "").strip()})
        return _intake(request, session, camp, shown, answers, 422)
    camp.profile_json, camp.status, camp.progress = profile.model_dump_json(), "running", ""
    session.add(camp)
    session.commit()
    from starlette.background import BackgroundTask

    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(run_in_background, request.app, camp.id))


@router.post("/campaigns/{campaign_id}/refine")
def refine(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """Same search with changed details, as a new campaign: earlier results and approvals stay untouched."""
    old = session.get(Campaign, campaign_id)
    if old is None:
        raise HTTPException(404)
    status = "intake" if old.profile_json else "drafting"
    camp = Campaign(
        mode=old.mode, concept=old.concept, description=old.description, csv_text=old.csv_text, profile_json=old.profile_json, status=status
    )
    session.add(camp)
    session.commit()
    session.refresh(camp)
    from starlette.background import BackgroundTask

    task = None if camp.status == "intake" else BackgroundTask(draft_in_background, request.app, camp.id)
    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=task)


@router.get("/campaigns/{campaign_id}/label", response_class=HTMLResponse)
def label(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """Rate results one by one in random order and without the score, so that the evaluation is not biased by it."""
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404)
    orgs = list(session.exec(select(Organisation).where(Organisation.campaign_id == campaign_id).order_by(Organisation.id)))
    random.Random(campaign_id).shuffle(orgs)
    done = set(session.exec(select(BlindRating.organisation_id).where(BlindRating.organisation_id.in_([o.id for o in orgs]))))
    open_ = [o for o in orgs if o.id not in done]
    skipped = {int(x) for x in request.query_params.get("skip", "").split(",") if x.isdigit()}
    org = next((o for o in open_ if o.id not in skipped), None)
    text = ""
    if org:
        cand = Candidate(name=org.name, title=org.title or None, source=org.source, source_url=org.source_url, raw=json.loads(org.raw_json))
        enrich = getattr(request.app.state.services.sources.get(org.source), "enrich", None)
        if enrich:
            try:
                enrich(cand)
                text = cand.description
            except Exception:  # the link to the source is still there
                text = ""
    skip = ",".join(str(i) for i in sorted(skipped | ({org.id} if org else set())))
    return render(request, "label.html", page="campaign", c=camp, o=org, text=text, done=len(done), total=len(orgs), skip=skip)


@router.get("/orgs/{org_id}", response_class=HTMLResponse)
def org(org_id: int, request: Request, session: Session = Depends(get_session)):
    o = session.get(Organisation, org_id)
    if o is None:
        raise HTTPException(404)
    view = campaign_view(session, o.campaign_id)
    data = next(x for x in view["organisations"] if x["id"] == org_id)
    data["campaign_id"] = o.campaign_id
    camp = session.get(Campaign, o.campaign_id)
    return render(request, "org.html", o=data, m=data["message"], mode=view["mode"], page="org", tracks=TRACK_STATES, **_look(camp))


@router.get("/documents", response_class=HTMLResponse)
def documents(request: Request, session: Session = Depends(get_session), error: str = ""):
    return render(request, "documents.html", page="docs", docs=session.exec(select(Document)).all(), error=error)


@router.post("/documents")
async def upload(request: Request, file: UploadFile = File(...), attach: str = Form(""), session: Session = Depends(get_session)):
    data = await file.read()
    name = Path(file.filename or "dokument.txt").name
    try:
        text = extract_text(name, data)
    except ValueError as e:
        return render(request, "documents.html", 422, page="docs", docs=session.exec(select(Document)).all(), error=str(e))
    folder = Path(request.app.state.settings.data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    doc = add_document(session, name, text, request.app.state.services.embedder)
    doc.path, doc.attach = str(folder / name), bool(attach)
    session.add(doc)
    session.commit()
    return RedirectResponse("/documents", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    s = request.app.state.settings
    return render(request, "settings.html", page="settings", s=s, usage=request.app.state.services.llm.usage, ua=user_agent(s))
