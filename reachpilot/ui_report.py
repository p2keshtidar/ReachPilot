"""The report for a customer: who was found, why just now, where that is written, and what has come back. One page per five companies, on paper."""

import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from reachpilot.db import get_session
from reachpilot.firm import sender_of
from reachpilot.models import Campaign
from reachpilot.supplies import BY_ID
from reachpilot.ui import render
from reachpilot.views import campaign_view

router = APIRouter()
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
CREDIT = {  # what the licences want to be said
    "openstreetmap": "© OpenStreetMap-Mitwirkende, ODbL, openstreetmap.org/copyright",
    "vergabe": "Öffentliche Vergabedaten, Bekanntmachungsservice des Bundes, CC0",
    "ausschreibungen": "Öffentliche Vergabedaten, Bekanntmachungsservice des Bundes, CC0",
    "cordis": "CORDIS, © Europäische Union, CC BY 4.0",
    "arbeitsagentur": "Jobbörse der Bundesagentur für Arbeit",
    "arbeitnow": "Arbeitnow",
    "csv": "Ihre eigene Liste",
}


def _from_map(org: dict) -> list[str]:
    """Some companies are found in open data, but their address or phone comes from the map. Its licence wants that said."""
    return [c["value"] for c in org["contacts"] if (c["source_url"] or "").startswith("https://www.openstreetmap.org/")]


def summary(orgs: list[dict], found: int) -> dict:
    """Only what can be counted. No promise and no estimate."""
    states = [o["track"] for o in orgs]
    return {
        "found": found,
        "shown": len(orgs),
        "reason": sum(bool(o["occasion"]) for o in orgs),
        "letters": sum(bool(o["message"] and o["message"]["body"]) and any(c["kind"] == "address" for c in o["contacts"]) for o in orgs),
        "sent": sum(s != "open" for s in states),
        "answered": sum(s in ("answered", "won", "lost") for s in states),
        "won": states.count("won"),
    }


def _found(progress: str) -> int:
    """How many the sources knew before the best were chosen. A search may have run several times: the largest number counts."""
    return max((int(n) for n in re.findall(r"^\w+: (\d+) Treffer$", progress, re.M)), default=0)


@router.get("/campaigns/{campaign_id}/report", response_class=HTMLResponse)
def report(campaign_id: int, request: Request, top: int = 30, new: int = 0, session: Session = Depends(get_session)):
    camp = session.get(Campaign, campaign_id)
    if camp is None or camp.mode == "audience":
        raise HTTPException(404, "Diese Suche gibt es nicht.")
    view = campaign_view(session, campaign_id)
    good = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
    if new and camp.delivered:  # only what the last report did not have yet
        good = [o for o in good if o["found"] > camp.delivered]
    orgs = good[: max(1, min(top, 100))]
    if not orgs:
        raise HTTPException(404, "Seit dem letzten Bericht ist noch nichts dazugekommen." if new else "In dieser Suche gibt es noch keine Treffer.")
    for o in orgs:
        first = {}
        for c in o["contacts"]:
            first.setdefault(c["kind"], c["value"])
        o["first"] = first
        o["address_by_map"] = o["source"] != "openstreetmap" and first.get("address") in _from_map(o)
    today = date.today()
    extra = {
        "me": sender_of(session, camp, request.app.state.services.sender_name),
        "day": f"{today.day}. {MONTHS[today.month - 1]} {today.year}",
        "month": f"{MONTHS[today.month - 1]} {today.year}",
        "sum": summary(orgs, max(len(view["organisations"]), _found(camp.progress))),
        "only_new": bool(new and camp.delivered),
        "need": BY_ID.get(view["profile"].get("supply") or ""),
        "credits": list(dict.fromkeys(CREDIT.get(s, s) for s in [o["source"] for o in orgs] + ["openstreetmap"] * any(_from_map(o) for o in orgs))),
    }
    return render(request, "report.html", c=view, orgs=orgs, back=f"/campaigns/{campaign_id}", **extra)
