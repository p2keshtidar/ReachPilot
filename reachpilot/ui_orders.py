"""Orders of customers: what a customer sells, where, and how many firms have just won a contract that needs it. A report every month."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from reachpilot.api import run_in_background
from reachpilot.db import get_session
from reachpilot.firm import Firm, firms, in_a_sentence, load_firm
from reachpilot.models import Campaign, Organisation
from reachpilot.profile import TargetProfile
from reachpilot.supplies import BY_ID, SUPPLIES
from reachpilot.ui import render

router = APIRouter()
CONCEPT, DAYS = "clients", 31


def order_profile(supply: str, region: str, km: int, text: str, most: int) -> TargetProfile:
    return TargetProfile(
        mode="sales", concept=CONCEPT, offer_summary=text, regions=[region], radius_km=km, sources=["awards"], supply=supply,
        max_results=most, max_drafts=5, use_documents=False,
    )  # fmt: skip


def counts(request: Request, region: str, km: int) -> list[tuple]:
    """Every kind of offer with the number of firms that won something for it in the last month, the richest first."""
    source = request.app.state.services.sources.get("vergabe")
    if not region or not hasattr(source, "per_supply"):
        return [(s, None) for s in SUPPLIES]
    found = source.per_supply(order_profile("", region, km, "-", 30), DAYS)
    return sorted(((s, found[s.id]) for s in SUPPLIES), key=lambda x: -x[1])


def sentence(firm: Firm) -> str:
    """What the letter says about the offer, as the website of the customer puts it. The user checks and changes it."""
    return in_a_sentence(firm.offers[0])[:600] if firm.offers else ""


@router.get("/orders", response_class=HTMLResponse)
def orders(request: Request, region: str = "", km: int = 50, error: str = "", session: Session = Depends(get_session)):
    region, km = " ".join(region.split())[:80], min(max(km, 5), 200)
    try:
        kinds = counts(request, region, km)
    except ValueError as e:
        kinds, error = [(s, None) for s in SUPPLIES], str(e)
    except Exception:
        kinds, error = [(s, None) for s in SUPPLIES], "Die Vergabedaten sind gerade nicht erreichbar. Versuch es in ein paar Minuten noch einmal."
    running = []
    for camp in session.exec(select(Campaign).where(Campaign.sender_id != None).order_by(Campaign.id.desc())):  # noqa: E711
        profile = TargetProfile.model_validate_json(camp.profile_json) if camp.profile_json and camp.mode == "sales" else None
        if not profile or not profile.supply:
            continue
        days = list(session.exec(select(Organisation.found).where(Organisation.campaign_id == camp.id, Organisation.source != "find")))
        me = load_firm(session, camp.sender_id)
        new, name = sum(d > camp.delivered for d in days), me.firm if me else ""
        running.append({"c": camp, "firm": name, "all": len(days), "new": new, "last": camp.delivered[:10]})
    extra = {"region": region, "km": km, "kinds": kinds, "firms": firms(session), "running": running, "error": error, "sentence": sentence}
    return render(request, "orders.html", page="orders", **extra)


@router.post("/orders")
def start(
    request: Request,
    firm: int = Form(...),
    supply: str = Form(...),
    region: str = Form(...),
    km: int = Form(50),
    pitch: str = Form(""),
    most: int = Form(30),
    session: Session = Depends(get_session),
):
    me, place, text = load_firm(session, firm), " ".join(region.split())[:80], " ".join(pitch.split())[:600]
    if me is None or supply not in BY_ID or not place or len(text) < 10:
        raise HTTPException(422, "Es fehlt noch etwas: Kunde, Angebot in einem Satz, Branche und Region.")
    profile = order_profile(supply, place, min(max(km, 5), 200), text, min(max(most, 5), 60))
    camp = Campaign(mode="sales", concept=CONCEPT, description=f"{BY_ID[supply].name}: Firmen für {me.short} rund um {place}", status="running")
    camp.profile_json, camp.sender_id = profile.model_dump_json(), firm
    session.add(camp)
    session.commit()
    session.refresh(camp)
    return RedirectResponse(f"/campaigns/{camp.id}", status_code=303, background=BackgroundTask(run_in_background, request.app, camp.id))


@router.post("/api/orders/{campaign_id}/delivered")
def delivered(campaign_id: int, session: Session = Depends(get_session)) -> dict:
    """The report is with the customer. The next one shows only what comes after it."""
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404, "Diesen Auftrag gibt es nicht.")
    camp.delivered = datetime.now(UTC).replace(tzinfo=None).isoformat()
    session.add(camp)
    session.commit()
    return {"day": camp.delivered[:10]}
