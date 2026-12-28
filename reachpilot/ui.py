"""Server-rendered pages."""

import json
import random
import re
from calendar import month_name
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from markupsafe import Markup
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData

from reachpilot import linkedin, watch
from reachpilot.accounts import contacts_state, google_key, is_mine, load_mine, login_page, possible
from reachpilot.again import is_outdated
from reachpilot.air import credits
from reachpilot.api import draft_in_background, fill_at_once, plan_posts, prepare_in_background, run_in_background
from reachpilot.choices import OPEN_DAYS, OPEN_HOURS, defaults, in_english, moved, questions_of, state_of
from reachpilot.city import tile_at
from reachpilot.concepts import BY_ID, TREE, WHO, get
from reachpilot.db import get_session
from reachpilot.desk import desk, follow_up, history, in_words
from reachpilot.firm import firms, sender_of
from reachpilot.frames import picture_idea
from reachpilot.hours import odd_days
from reachpilot.i18n import translator
from reachpilot.instant import instant_profile
from reachpilot.intake import filled, is_sibling, items, number, siblings
from reachpilot.intent import find_goals, micro_goal
from reachpilot.me import load_me
from reachpilot.models import MODES, TRACK_STATES, BlindRating, Blocked, Campaign, Document, Entry, Organisation, Post, Project
from reachpilot.occasions import money
from reachpilot.path import consent_of, plan
from reachpilot.pictures import hello, picture, ready_for, world_of
from reachpilot.profile import TargetProfile, missing_fields
from reachpilot.quotes import euros
from reachpilot.rag import add_document, clean_name, extract_text, keep_file
from reachpilot.said import speaker
from reachpilot.send.policy import advice, is_legal_person
from reachpilot.services import user_agent
from reachpilot.short import in_short
from reachpilot.social import MAX_POSTS, PLATFORMS, TONES, Brief, missing, suitable
from reachpilot.sources.base import Candidate
from reachpilot.spelling import mended
from reachpilot.times import in_english as time_in_english
from reachpilot.tour import centre_of, point_of
from reachpilot.views import campaign_view, finds_of, progress_of, radar
from reachpilot.ways import GROUPS, for_many, for_match, ways
from reachpilot.ways import done as done_ways
from reachpilot.where import first_words, places, searched, wider

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# after an update the browser must load the new scripts, not the ones it kept
templates.env.globals["static_version"] = str(int(max(f.stat().st_mtime for f in (Path(__file__).parent / "static").iterdir())))


def safe_url(value: str | None) -> str:
    """Only http(s) links reach an href; anything else (javascript:, data:) becomes a harmless '#'."""
    v = (value or "").strip()
    return v if v.lower().startswith(("http://", "https://")) else "#"


def tel(value: str | None) -> str:
    """'+49 (0) 69 / 12 34' becomes '+49691234', which every phone understands."""
    v = (value or "").replace("(0)", "")
    return ("+" if v.strip().startswith("+") else "") + re.sub(r"\D", "", v)


DAYS = {"de": "Mo Di Mi Do Fr Sa So".split(), "en": "Mon Tue Wed Thu Fri Sat Sun".split()}


@pass_context
def day(context, value: str | date) -> str:
    """'2027-01-14' becomes 'Do, 14. Januar', or 'Thu, 14 January' in English."""
    d = date.fromisoformat(value) if isinstance(value, str) else value
    lang = context.get("lang", "de")
    return f"{DAYS[lang][d.weekday()]}, {in_words(d) if lang == 'de' else f'{d.day} {month_name[d.month]}'}"


@pass_context
def euro(context, value: float) -> str:
    text = money(value)
    return text if context.get("lang", "de") == "de" else f"€{text[:-2].replace('.', ',')}"


def local(value: datetime) -> str:
    """Times are stored in UTC and shown in the time of this computer."""
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone().strftime("%d.%m.%Y, %H:%M")


templates.env.filters |= {"safe_url": safe_url, "tel": tel, "day": day, "local": local, "euro": euro, "eur": euros}
router = APIRouter()


def language(request: Request) -> str:
    return "en" if (request.query_params.get("lang") or request.cookies.get("lang")) == "en" else "de"


def render(request: Request, name: str, status: int = 200, **ctx) -> HTMLResponse:
    lang = language(request)
    waiting, companies = 0, []
    if hasattr(request.app.state, "engine"):  # nobody is logged in yet: there is nothing to count
        with Session(request.app.state.engine) as session:
            waiting = desk(session).open  # for the number next to "Today"
            companies = firms(session)
    shared = {
        "lang": lang,
        "user": getattr(request.app.state, "user", None),
        "guest": not hasattr(request.app.state, "engine"),
        "t": translator(lang),
        "own": speaker(lang),
        "menu": lambda o: o.get("menu", ("", ""))[lang == "en"],  # what a restaurant serves
        "tracks": TRACK_STATES,
        "waiting": waiting,
        "firm_name": translator(lang)("nav_firm") if companies else "",
        "odd_days": odd_days(date.today()),
        "quick": getattr(request.app.state.services, "quick", False),
        "business": getattr(request.app.state.services, "business", False),
        "lang_url": str(request.url.include_query_params(lang="de" if lang == "en" else "en").replace(scheme="", netloc="")),
    }
    resp = templates.TemplateResponse(request, name, shared | ctx, status_code=status)
    if request.query_params.get("lang"):
        resp.set_cookie("lang", lang, max_age=3600 * 24 * 365, samesite="lax")
    return resp


def _entries(request: Request) -> list[dict]:
    """The tree for the start page, in the language of the page."""
    i = 1 if language(request) == "en" else 0
    return [
        {
            "id": c.id,
            "door": c.door,
            "who": c.who,
            "area": c.area[i],
            "goal": c.goal[i],
            "micro": c.micro[i],
            "example": c.example,
            "map": c.mode != "audience",
            "words": " ".join([*c.words, *c.must, *c.industries, *(c.goal + c.micro + c.area)]),
        }
        for c in TREE
    ]


def _index(request: Request, session: Session, status: int = 200, error: str = "", form: dict | None = None):
    if request.app.state.services.meaning:
        request.app.state.services.meaning.wake()  # the first sentence comes in a few seconds
    campaigns = session.exec(select(Campaign).where(Campaign.project_id == 0).order_by(Campaign.id.desc()).limit(20)).all()
    form = form or {"concept": request.query_params.get("concept", ""), "description": ""}
    door = BY_ID[form["concept"]].door if form["concept"] in BY_ID else ""
    how_far = progress_of(session, [c.id for c in campaigns])
    listed = [(c, get(c.concept, c.mode), how_far[c.id]) for c in campaigns]
    return render(
        request,
        "index.html",
        status,
        page="start",
        campaigns=listed,
        projects=session.exec(select(Project).order_by(Project.id.desc()).limit(6)).all(),
        tree=TREE,
        who=WHO,
        entries=_entries(request),
        error=error,
        form=form,
        door=door,
    )


@router.get("/", response_class=HTMLResponse)
def index(request: Request, session: Session = Depends(get_session)):
    return _index(request, session)


@router.post("/campaigns")
async def create(
    request: Request,
    mode: str = Form(""),
    concept: str = Form(""),
    description: str = Form(""),
    csv: UploadFile | None = File(None),
    session: Session = Depends(get_session),
):
    if concept not in BY_ID and not mode and description.strip():  # sent before a goal was chosen: then the sentence decides
        goals = await run_in_threadpool(find_goals, description, meaning=request.app.state.services.meaning)
        concept = next((h.id for h in goals), "")
    if concept in BY_ID:
        mode = BY_ID[concept].mode
    mode = mode or "sales"
    if mode not in MODES or not description.strip():
        chosen = {"concept": get(concept, mode).id, "description": description}
        return _index(request, session, 422, "Beschreibe bitte kurz, was du anbietest oder suchst.", chosen)
    read = mended(description) if mode == "job_application" else in_short(description)  # a job is called "Facharzt für Orthopädie"
    concept = micro_goal(read, get(concept, mode).id)  # "Kitaplatz" said more than the goal that was clicked
    csv_text = ""
    if csv is not None and csv.filename:
        csv_text = (await csv.read()).decode("utf-8-sig", errors="replace")
    camp = Campaign(mode=mode, concept=concept, description=description.strip(), csv_text=csv_text, status="drafting")
    session.add(camp)
    session.commit()
    session.refresh(camp)
    from starlette.background import BackgroundTask

    # most descriptions are clear enough for code: then the form is there with the very next page
    at_once = await run_in_threadpool(fill_at_once, request.app, camp.id)
    task = prepare_in_background if at_once else draft_in_background
    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(task, request.app, camp.id))


@router.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
def campaign(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    camp = session.get(Campaign, campaign_id)
    if camp and camp.mode == "audience":
        return _audience_page(request, session, camp)
    view = campaign_view(session, campaign_id)
    if view["status"] == "intake":
        return _intake(request, session, session.get(Campaign, campaign_id))
    new_since = camp.seen if camp.watch else ""
    if camp.watch and camp.status == "ready":
        camp.seen = watch.now().isoformat()
        session.add(camp)
        session.commit()
    hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
    fresh = [o for o in hits if o["track"] == "open"]
    has = {kind: [o for o in fresh if any(c["kind"] == kind for c in o["contacts"])] for kind in ("phone", "address")}
    extra = {
        "finds": finds_of(session, campaign_id),
        "elsewhere": _elsewhere(session, TargetProfile.model_validate_json(camp.profile_json)) if camp.profile_json else None,
        "wider": wider(TargetProfile.model_validate_json(camp.profile_json)) if camp.profile_json and camp.mode != "job_application" else [],
        "new_since": new_since,
        "replies": len(
            set(
                session.exec(
                    select(Entry.organisation_id)
                    .join(Organisation, Organisation.id == Entry.organisation_id)
                    .where(Organisation.campaign_id == campaign_id, Entry.kind == "reply")
                )
            )
        ),
        "around": radar(hits),
        "more": _unread(camp.progress) if camp.status != "running" else 0,
        "town": (town(request, hits) or {}) | {"part": True} if camp.status != "running" else None,
        "street_photos": request.app.state.services.street is not None,
        "phones": len(has["phone"]) if camp.mode != "job_application" else 0,
        "outdated": camp.status == "ready" and bool(hits) and is_outdated(view["profile"]),
        "letters": sum(1 for o in has["address"] if o["message"] and o["message"]["body"] and o["message"]["channel"] == "letter"),
    }
    return render(request, "campaign.html", c=view, page="campaign", step=2, **extra, **_look(camp))


def _unread(progress: str) -> int:
    """How many places the last run found but did not read any more."""
    found = re.findall(r"Vorauswahl: die (\d+) besten von (\d+)", progress)
    return int(found[-1][1]) - int(found[-1][0]) if found else 0


def town(request: Request, hits: list[dict], order: list[int] = (), most: int = 24) -> dict | None:
    """What city.js needs to build the real town with a sign over every match."""
    source = request.app.state.services.city
    placed = [(rank, o, point_of(o["place"])) for rank, o in enumerate(hits, 1) if o["place"]]
    only = getattr(source, "only", None)  # the demo brings just the middle of its town
    placed = [x for x in placed if x[2] and (only is None or "{}-{}".format(*tile_at(x[2])) in only)][:most]
    if not placed or source is None:
        return None
    if in_round := sorted((x for x in placed if x[1]["id"] in order), key=lambda x: order.index(x[1]["id"])):
        placed = in_round
    lang = language(request)
    own, comma, matches = speaker(lang), "," if lang == "de" else ".", []
    for rank, o, point in placed:
        far = f"{o['place']['km']:g} km".replace(".", comma) if o["place"].get("km") is not None else ""
        sub = ", ".join(x for x in (o["title"], o["city"], far) if x)
        why = own((o["why"] or [o["about"]])[0] or "")[:170]
        matches.append({"id": o["id"], "rank": rank, "name": o["name"], "sub": sub, "why": why, "href": f"/orgs/{o['id']}", "point": point})
    return {
        "start": centre_of(placed[0][1]["place"]) or placed[0][2],
        "matches": matches,
        "url": "/api/city/{x}/{y}?d=8",
        "air": {"url": "/api/air/{z}/{x}/{y}", "by": credits()} if request.app.state.services.air else None,
        "v": templates.env.globals["static_version"],
        "only": only,
    }


@router.get("/ways", response_class=HTMLResponse)
def ways_page(request: Request, to: str = ""):
    """All the ways to reach somebody, sorted by whom."""
    shown = {to: GROUPS[to]} if to in GROUPS else GROUPS
    by_group = [(key, name, [w for w in ways() if key in w.groups]) for key, name in shown.items()]
    return render(request, "ways.html", page="start", groups=GROUPS, by_group=by_group, to=to if to in GROUPS else "", many=len(ways()))


def _gaps(text: str) -> Markup:
    """What the user has to fill in can be written right into the text. Copying takes what stands there."""
    parts = re.split(r"(\[[^\]\n]+\])", text)
    return Markup("").join(
        Markup('<span class="gap" contenteditable="plaintext-only" role="textbox" spellcheck="false" aria-label="{0}">{0}</span>').format(p)
        if i % 2
        else p
        for i, p in enumerate(parts)
    )


templates.env.filters["gaps"] = _gaps


def _elsewhere(session: Session, profile: TargetProfile) -> dict:
    """The sites where these people or companies are, with the search filled in. The user opens them, the app does not."""
    (was, wo), mine = searched(profile), load_mine(session)
    found = places(profile, lambda site: is_mine(site, mine))
    return {"places": found, "mine": {p.site.id for p in found if is_mine(p.site, mine)}, "was": was, "wo": wo, "text": first_words(profile)}


def _look(camp: Campaign) -> dict:
    concept = get(camp.concept, camp.mode)
    return {"k": concept, "door": concept.door, "who": WHO}


def _intake(request: Request, session: Session, camp: Campaign, profile: TargetProfile | None = None, status: int = 200):
    profile = profile or TargetProfile.model_validate_json(camp.profile_json)
    plan, english = get(camp.concept, camp.mode), language(request) == "en"
    t = translator(language(request))
    return render(
        request,
        "intake.html",
        status,
        page="campaign",
        step=1,
        **_look(camp),
        c=camp,
        p=profile,
        questions=questions_of(camp.concept, camp.mode),
        world=world_of(camp.concept),
        picture=picture,
        hello=hello,
        ready_for=ready_for,
        w=lambda text: t(in_english(text) if english else text),
        when=lambda time: time_in_english(f"{time} geöffnet").removeprefix("open ") if english else time,
        state=state_of(profile),
        siblings=siblings(plan),
        usual=defaults(camp.concept, camp.mode),
        days=OPEN_DAYS,
        hours=OPEN_HOURS,
        has_docs=session.exec(select(Document)).first() is not None,
        senders=firms(session),
        missing=missing_fields(profile, bool(camp.csv_text)),
        tried=status != 200,
        elsewhere=_elsewhere(session, profile) if plan.door == "people" else None,
    )


def _audience_page(request: Request, session: Session, camp: Campaign, brief: Brief | None = None, status: int = 200):
    brief = brief or (Brief.model_validate_json(camp.profile_json) if camp.profile_json else Brief(goal=camp.description))
    if camp.status == "intake":
        has_docs = session.exec(select(Document)).first() is not None
        extra = {
            "missing": missing(brief),
            "tried": status != 200,
            "platforms": suitable(brief.concept),
            "tones": TONES,
            "has_docs": has_docs,
            "most": MAX_POSTS,
        }
        return render(request, "brief.html", status, page="campaign", c=camp, b=brief, step=1, **extra, **_look(camp))
    posts = plan_posts(session, camp.id)
    days = [(date.fromisoformat(d), list(group)) for d, group in groupby(posts, key=lambda p: p.day)]
    ideas = {p.id: picture_idea(p.platform, p.kind, i // max(len(brief.platforms), 1)) for i, p in enumerate(posts)}
    extra = {"days": days, "weeks": _weeks(days, language(request)), "ideas": ideas, "platforms": PLATFORMS}
    return render(request, "plan.html", page="campaign", c=camp, b=brief, step=2, ways=for_many(get(camp.concept, camp.mode)), **extra, **_look(camp))


def _weeks(days: list[tuple[date, list[Post]]], lang: str) -> list[list[dict]]:
    """Whole weeks from the first to the last post, for the overview above the texts."""
    if not days:
        return []
    planned = dict(days)
    monday = min(planned) - timedelta(days=min(planned).weekday())
    out = []
    while monday <= max(planned):
        week = [monday + timedelta(days=i) for i in range(7)]
        done = {d: all(p.status == "published" for p in planned[d]) for d in week if d in planned}
        out.append([{"name": DAYS[lang][d.weekday()], "date": d, "posts": planned.get(d, []), "done": done.get(d, False)} for d in week])
        monday += timedelta(days=7)
    return out


def _start_audience(request: Request, session: Session, camp: Campaign, form: dict[str, str], platforms: list[str]):
    old = Brief.model_validate_json(camp.profile_json)
    brief = old.model_copy(
        update={k: form.get(k, "").strip() for k in ("goal", "subject", "audience", "facts", "next_step", "articles")}
        | {
            "platforms": [p for p in PLATFORMS if p in platforms],
            "tone": form.get("tone") if form.get("tone") in TONES else old.tone,
            "voice": "wir" if form.get("voice") == "wir" else "ich",
            "address": "du" if form.get("address") == "du" else "Sie",
            "avoid": items(form.get("avoid", "")),
            "use_documents": "use_documents" in form,
            "per_week": number(form.get("per_week", ""), 1, 5, old.per_week),
            "weeks": number(form.get("weeks", ""), 1, 8, old.weeks),
            "start": form.get("start", ""),
            "event_date": form.get("event_date", "") if get(old.concept, "audience").plan == "event" else "",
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
    """The same goal on the other way: from a posting plan of earlier days to a search."""
    old = session.get(Campaign, campaign_id)
    if old is None or to not in ("sales", "inquiry") or to == old.mode:
        raise HTTPException(404)
    camp = Campaign(mode=to, concept=get("", to).id, description=old.description, status="drafting", sender_id=old.sender_id)
    session.add(camp)
    session.commit()
    session.refresh(camp)
    from starlette.background import BackgroundTask

    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(draft_in_background, request.app, camp.id))


def _given(raw: FormData) -> dict[str, list[str]]:
    return {name: [str(x) for x in raw.getlist(name)] for name in raw}


def _sender(session: Session, camp: Campaign, form: dict[str, str]) -> None:
    if form.get("sender", "").isdigit():
        camp.sender_id = int(form["sender"]) if int(form["sender"]) in {i for i, _ in firms(session)} else 0


@router.post("/campaigns/{campaign_id}/goal")
async def another_goal(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """The same request with another sub-goal, and so with other questions. What stands in the form comes along."""
    camp, raw = session.get(Campaign, campaign_id), await request.form()
    to = str(raw.get("to", ""))
    if camp is None or camp.mode == "audience" or not is_sibling(camp.concept, to):
        raise HTTPException(404)
    if camp.status != "intake":
        raise HTTPException(409, "Diese Suche wurde schon gestartet.")
    own_map = request.app.state.services.sources.get("openstreetmap")
    is_town, is_district = getattr(own_map, "is_town", lambda name: True), getattr(own_map, "is_district", None)
    profile = filled(TargetProfile.model_validate_json(camp.profile_json), _given(raw))
    fresh = await run_in_threadpool(instant_profile, camp.description, camp.mode, to, is_town, is_district)
    camp.profile_json, camp.concept = moved(profile, to, fresh).model_dump_json(), to
    _sender(session, camp, {k: str(v) for k, v in raw.items()})
    session.add(camp)
    session.commit()
    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303)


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
    profile = filled(TargetProfile.model_validate_json(camp.profile_json), _given(raw))
    _sender(session, camp, form)
    if missing_fields(profile, bool(camp.csv_text)):
        return _intake(request, session, camp, profile, 422)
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
    camp.sender_id = old.sender_id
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


TABS = {
    "sales": ("letter", "call", "email", "form", "linkedin"),
    "inquiry": ("email", "form", "call", "letter", "linkedin"),
    "job_application": ("email", "form", "letter", "call", "linkedin"),
}


@router.get("/orgs/{org_id}", response_class=HTMLResponse)
def org(org_id: int, request: Request, session: Session = Depends(get_session)):
    o = session.get(Organisation, org_id)
    if o is None:
        raise HTTPException(404)
    if o.source == "find":
        camp = session.get(Campaign, o.campaign_id)
        find = finds_of(session, camp.id, org_id)[0]
        return render(request, "find.html", o=find, c=camp, m=find["message"], entries=history(session, org_id), page="org", **_look(camp))
    view = campaign_view(session, o.campaign_id)
    data = next(x for x in view["organisations"] if x["id"] == org_id)
    data["campaign_id"] = o.campaign_id
    camp = session.get(Campaign, o.campaign_id)
    first = {c["kind"]: c["value"] for c in reversed(data["contacts"])}
    me = sender_of(session, camp, request.app.state.services.sender_name)
    concept = get(camp.concept, camp.mode)
    tabs = TABS[camp.mode]
    step_by_step = camp.mode != "job_application" and concept.who in ("company", "group")
    path = plan(session, o, camp, me) if step_by_step else []
    extra = {
        "path": path,
        "consent": consent_of(session, org_id),
        "person": next((c["value"] for c in data["contacts"] if c["kind"] == "person" and c["source_url"] == "selbst eingetragen"), "")
        or first.get("person", ""),
        "maybe_alone": camp.mode == "sales" and not is_legal_person(o.name),
        "open_tab": "linkedin" if any(s.state == "done" for s in path) else data["message"]["channel"] if data["message"] else "linkedin",
        "tabs": tabs,
        "ways": for_match(session, o, camp, me),
        "gone": done_ways(session, org_id),
        "hints": {key: advice(camp.mode, concept.who, key) for key in tabs},
        "place": first.get("address", ""),
        "phone": first.get("phone", ""),
        "form": first.get("form", ""),
        "street_photos": request.app.state.services.street is not None,
        "entries": (entries := history(session, org_id)),
        # who was only connected with has seen no offer yet: there the next step says what to write
        "again": ""
        if any(s.state == "done" for s in path) and not any(e.kind in ("sent", "call") for e in entries)
        else follow_up(session, o, "\n".join(me.signature)),
    }
    return render(request, "org.html", o=data, m=data["message"], mode=view["mode"], page="org", **extra, **_look(camp))


@router.get("/documents", response_class=HTMLResponse)
def documents(request: Request, session: Session = Depends(get_session), error: str = ""):
    return render(request, "documents.html", page="docs", docs=session.exec(select(Document)).all(), error=error)


@router.post("/documents")
async def upload(request: Request, file: UploadFile = File(...), attach: str = Form(""), session: Session = Depends(get_session)):
    data = await file.read()
    name = clean_name(file.filename)
    try:
        text = await run_in_threadpool(extract_text, name, data)
        path = keep_file(Path(request.app.state.settings.data_dir), name, data)
    except ValueError as e:
        return render(request, "documents.html", 422, page="docs", docs=session.exec(select(Document)).all(), error=str(e))
    doc = await run_in_threadpool(add_document, session, name, text, request.app.state.services.embedder)
    doc.path, doc.attach = str(path), bool(attach)
    session.add(doc)
    session.commit()
    return RedirectResponse("/documents", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, session: Session = Depends(get_session), saved: str = ""):
    return show_settings(request, session, saved)


def show_settings(request: Request, session: Session, saved: str = "", contacts_error: str = "") -> HTMLResponse:
    s = request.app.state.settings
    services = request.app.state.services
    user, mine = getattr(request.app.state, "user", None), load_mine(session)
    shown: dict[str, Blocked] = {}
    for b in session.exec(select(Blocked).order_by(Blocked.id.desc())):
        shown.setdefault(b.name, b)  # an organisation is blocked by domain and by name
    extra = {
        "me": load_me(session, services.sender_name),
        "sites": possible(),
        "mine": mine,
        "known": contacts_state(session),
        "saved": saved,
        "contacts_error": contacts_error,
        "blocked": list(shown.values()),
        "google_key": google_key(session),
        "linkedin": linkedin.connected(session),
        "can_linkedin": user is not None and linkedin.possible(s),
        "logins": [(a.name, login_page(a.id)) for a in possible() if a.id in mine],
        "technical": user is None or user.owner,
        "can_backup": ":memory:" not in s.db_url and s.db_url != "sqlite://",
    }
    return render(request, "settings.html", 422 if contacts_error else 200, page="settings", s=s, usage=services.llm.usage, ua=user_agent(s), **extra)
