"""The page for people who want to open something: the real town, coloured by how well each corner suits the trade."""

import base64

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from reachpilot.geo import Point, at_postcode, at_town
from reachpilot.said import speaker
from reachpilot.spots import TRADES, Finder, Report, Spot, explain, learned, load, texture
from reachpilot.ui import language, render, templates

router = APIRouter()
KEPT = 6  # towns and trades in memory


def where(request: Request, place: str) -> Point | None:
    found = at_postcode(place) if place.strip().isdigit() else at_town(place)
    ask = getattr(request.app.state.services.sources.get("openstreetmap"), "position", None)  # the middle of a town, not of its postal codes
    return (ask(place) if ask else None) or (found[0], found[1]) if found else (ask(place) if ask else None)


def finder(request: Request, trade: str, place: str) -> Finder | None:
    """None if nobody knows the place."""
    if not hasattr(request.app.state, "spots"):
        request.app.state.spots = {}
    kept: dict = request.app.state.spots
    key = (trade, place.strip().lower())
    if key not in kept:
        point = where(request, place)
        if point is None:
            return None
        while len(kept) >= KEPT:
            kept.pop(next(iter(kept)))
        kept[key] = Finder(load(request.app.state.services.city, point), trade)
    return kept[key]


def shown(spot: Spot, report: Report, rank: int, lang: str) -> dict:
    own = speaker(lang)
    here = spot.street or (f"Ort {rank}" if lang == "de" else f"Place {rank}")
    return {
        "id": rank, "rank": rank, "name": here, "point": spot.point, "sub": "", "why": own(explain(spot, report, lang)),
        "suit": spot.suit, "room": spot.room, "score": spot.score, "href": "",
    }  # fmt: skip


@router.get("/spot", response_class=HTMLResponse)
def spot(request: Request, trade: str = "", place: str = ""):
    lang = language(request)
    extra = {"trades": TRADES, "trade": trade if trade in TRADES else "cafe", "place": place.strip()[:80], "unknown": False, "failed": False}
    if not extra["place"]:
        return render(request, "spot.html", page="start", city=None, **extra)
    try:
        found = finder(request, extra["trade"], extra["place"])
    except (httpx.HTTPError, ValueError, OSError):
        return render(request, "spot.html", 502, page="start", city=None, **extra | {"failed": True})
    if found is None or not len(found.cells):
        return render(request, "spot.html", 422, page="start", city=None, **extra | {"unknown": True})
    report = found.report()
    data = {
        "start": report.area.centre,
        "matches": [shown(s, report, i, lang) for i, s in enumerate(report.best, 1)],
        "rivals": [{"name": name, "point": point} for name, point in report.rivals],
        "heat": base64.b64encode(texture(report)).decode(),
        "ask": f"/api/spot?trade={found.key}&place=",
        "place": extra["place"],
        "url": "/api/city/{x}/{y}?d=8",
        "v": templates.env.globals["static_version"],
        "only": getattr(request.app.state.services.city, "only", None),
    }
    sure = learned()["trades"][found.key].get("auc", 0)
    return render(request, "spot.html", page="start", city=data, many=len(report.rivals), sure=sure, one=found.trade.one, **extra)


@router.get("/api/spot")
def corner(request: Request, trade: str, place: str, lat: float, lon: float, lang: str = "de") -> dict:
    """What the numbers say about a place somebody has clicked on."""
    if trade not in TRADES:
        raise HTTPException(404)
    found = finder(request, trade, place[:80])
    here = found.closest((lat, lon)) if found else None
    if here is None:
        raise HTTPException(404, "Hier steht kein Haus, das ich kenne.")
    return shown(here, found.report(), 0, "en" if lang == "en" else "de")
