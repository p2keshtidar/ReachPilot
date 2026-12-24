"""Working for a company: its profile, read from its own website, and one click from an offer to a search or a posting plan."""

import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from reachpilot.api import prepare_in_background
from reachpilot.concepts import BY_ID, get
from reachpilot.db import get_session
from reachpilot.firm import Firm, Offer, firms, goals_that_sell, in_a_sentence, load_firm, read_again, read_firm, save_firm
from reachpilot.me import load_me
from reachpilot.models import Campaign, Sender
from reachpilot.profile import DEFAULT_RADIUS, TargetProfile, from_goal, trades_in
from reachpilot.social import Brief
from reachpilot.ui import language, render

router = APIRouter()
api = APIRouter(prefix="/api")
SOCIAL = "people-company-kunden-ueber-linkedin-gewinnen"
USUAL = "firms-company-kunden-gewinnen"
TENDERS = "firms-company-ausschreibungen-finden"
GONE = "Diese Firma gibt es nicht mehr."


def _find(session: Session, firm_id: int) -> Firm:
    firm = load_firm(session, firm_id)
    if firm is None:
        raise HTTPException(404, GONE)
    return firm


class SiteIn(BaseModel):
    website: str = Field(min_length=4, max_length=200)


@api.post("/firms", status_code=201)
def new_firm(data: SiteIn, request: Request, session: Session = Depends(get_session)) -> dict:
    """Fills the profile of a company from its own website. The user checks and corrects it afterwards."""
    services = request.app.state.services
    me = load_me(session, services.sender_name)
    session.rollback()  # no open transaction while the website is read
    try:
        firm = read_firm(data.website, services.fetcher)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    firm.name = me.name
    return {"id": save_firm(session, firm)}


@api.put("/firms/{firm_id}")
def put_firm(firm_id: int, data: Firm, session: Session = Depends(get_session)) -> dict:
    pages = {o.name: o.link for o in _find(session, firm_id).offers}
    data.offers = [o for o in data.offers if o.name.strip()]
    for o in data.offers:
        o.link = o.link or pages.get(o.name, "")
        o.concept = o.concept if o.concept in BY_ID else ""
    return {"id": save_firm(session, data, firm_id)}


@api.post("/firms/{firm_id}/read")
def read_firm_again(firm_id: int, request: Request, session: Session = Depends(get_session)) -> dict:
    """New offers and facts from the website. What the user has changed stays."""
    old = _find(session, firm_id)
    session.rollback()  # no open transaction while the website is read
    try:
        new = read_firm(old.website, request.app.state.services.fetcher)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    before = len(old.offers)
    save_firm(session, both := read_again(old, new), firm_id)
    return {"new_offers": len(both.offers) - before}


@api.delete("/firms/{firm_id}")
def delete_firm(firm_id: int, session: Session = Depends(get_session)) -> dict:
    """The profile goes, the searches stay and belong to the user again."""
    row = session.get(Sender, firm_id)
    if row is None:
        raise HTTPException(404, GONE)
    for camp in session.exec(select(Campaign).where(Campaign.sender_id == firm_id)):
        camp.sender_id = 0
        session.add(camp)
    session.delete(row)
    session.commit()
    return {"deleted": firm_id}


@router.get("/firm", response_class=HTMLResponse)
def firm_home(request: Request, session: Session = Depends(get_session)):
    known = firms(session)
    if len(known) == 1:
        return RedirectResponse(f"/firm/{known[0][0]}", status_code=303)
    return render(request, "firms.html", page="firm", firms=known)


@router.get("/firm/{firm_id}", response_class=HTMLResponse)
def firm_page(firm_id: int, request: Request, session: Session = Depends(get_session)):
    firm = _find(session, firm_id)
    searches = session.exec(select(Campaign).where(Campaign.sender_id == firm_id).order_by(Campaign.id.desc()).limit(8)).all()
    last = next((c for c in searches if c.mode != "audience" and c.profile_json), None)
    region = (TargetProfile.model_validate_json(last.profile_json).regions or [""])[0] if last else ""
    i = 1 if language(request) == "en" else 0
    groups: dict[str, list[tuple[int, Offer]]] = {}
    for number, o in enumerate(firm.offers):
        if o.on:
            groups.setdefault(BY_ID[o.concept].goal[i] if o.concept in BY_ID else BY_ID[USUAL].goal[i], []).append((number, o))
    ordered = sorted(groups.items(), key=lambda g: -len(g[1]))
    calls = _calls(firm, region or firm.city, 50)
    source = request.app.state.services.sources.get("ausschreibungen") if calls else None
    try:
        many = source.count(calls) if source else 0
    except ValueError:  # a town nobody knows
        many = 0
    extra = {"trades": calls.industries if calls else [], "calls": many}
    extra |= {"goals": goals_that_sell(), "groups": ordered, "searches": searches, "region": region or firm.city, "others": len(firms(session)) > 1}
    return render(request, "firm.html", page="firm", f=firm, firm_id=firm_id, **extra)


def _search(firm: Firm, offer: Offer, region: str, radius: int) -> tuple[str, str, str]:
    """mode, concept and profile for customers who may need this offer."""
    concept = offer.concept if offer.concept in BY_ID else USUAL
    plan = get(concept)
    profile = TargetProfile(
        mode=plan.mode,
        concept=concept,
        offer_summary=in_a_sentence(offer),
        industries=plan.industries,
        regions=[region] if region else [],
        radius_km=radius or plan.radius or DEFAULT_RADIUS[plan.mode],
        must_have=plan.must,
        nice_to_have=plan.nice,
        exclusions=plan.no,
        use_documents=False,
        max_results=15,
        max_drafts=5,
        **from_goal(plan),
    )
    return plan.mode, concept, profile.model_dump_json()


def _calls(firm: Firm, region: str, radius: int) -> TargetProfile | None:
    """Public bodies that ask for offers in the trade of this company. None if its website names no trade."""
    plan = get(TENDERS)
    said = " ".join([firm.about, *(o.name for o in firm.offers[:12])])  # a text about an offer may name the trades of its customers
    trades = trades_in(said, plan)
    if not trades or not region:
        return None
    speaks = re.search(r"\b(?:wir|unser\w*)\b", firm.about, re.I)
    summary = firm.about if speaks else f"Über uns: {firm.about or ', '.join(trades)}"
    more = {"offer_summary": summary, "industries": trades, "regions": [region], "radius_km": radius}
    return TargetProfile(mode=plan.mode, concept=TENDERS, use_documents=False, max_results=15, max_drafts=5, **more, **from_goal(plan))


@router.post("/firm/{firm_id}/start")
def start_offer(
    firm_id: int,
    request: Request,
    offer: int = Form(...),
    way: str = Form("firms"),
    region: str = Form(""),
    radius: str = Form(""),
    session: Session = Depends(get_session),
):
    """From an offer to a filled form: companies that may need it, or posts about it."""
    firm, place = _find(session, firm_id), " ".join(region.split())[:80]
    km = int(radius) if radius.isdigit() and 0 < int(radius) <= 200 else 0
    calls = _calls(firm, place or firm.city, km or 50) if way == "calls" else None
    if not calls and not 0 <= offer < len(firm.offers):
        raise HTTPException(404, GONE)
    item = firm.offers[offer] if not calls else None
    if calls:
        title = f"Ausschreibungen für {firm.short} im Raum {calls.regions[0]}"
        camp = Campaign(mode=calls.mode, concept=TENDERS, description=title, profile_json=calls.model_dump_json())
    elif way == "people":
        facts = "\n".join([x for x in (item.pitch, *firm.facts[:6]) if x])
        brief = Brief(
            goal=f"{firm.short} soll für {item.name} bekannt werden. {item.pitch}".strip(),
            subject=item.name if len(item.name.split()) <= 4 else "",
            audience="Geschäftsführung mittelständischer Firmen",
            facts=facts,
            platforms=["LinkedIn"],
            voice="wir",
            next_step=f"Mehr dazu: {firm.website}" if firm.website else "",
            articles=firm.website,
            page=item.link,
            concept=SOCIAL,
        )
        camp = Campaign(mode="audience", concept=SOCIAL, description=f"{item.name}: Beiträge für {firm.short}", profile_json=brief.model_dump_json())
    else:
        mode, concept, profile = _search(firm, item, place, km)
        where = f" im Raum {place}" if place else ""
        camp = Campaign(mode=mode, concept=concept, description=f"{item.name}: Kunden für {firm.short}{where}", profile_json=profile)
    camp.status, camp.sender_id = "intake", firm_id
    session.add(camp)
    session.commit()
    session.refresh(camp)
    task = BackgroundTask(prepare_in_background, request.app, camp.id)
    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=task)
