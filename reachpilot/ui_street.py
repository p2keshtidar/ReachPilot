"""Standing in the street in front of a match: real photos all around, and Google Street View where nobody has taken a free one yet."""

from collections.abc import Callable

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from reachpilot.accounts import google_key, save_google_key
from reachpilot.city import ZOOM
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.geo import Point
from reachpilot.models import Campaign
from reachpilot.security import HEADERS
from reachpilot.street import CELL, KEY, Street, cell_at, google
from reachpilot.ui import language, render, town
from reachpilot.views import campaign_view

router = APIRouter()


def _street(request: Request) -> Street:
    source = request.app.state.services.street
    if source is None:
        raise HTTPException(404)
    return source


@router.get("/campaigns/{campaign_id}/street", response_class=HTMLResponse)
def street(campaign_id: int, request: Request, at: int = 0, session: Session = Depends(get_session)):
    _street(request)
    view = campaign_view(session, campaign_id)
    hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
    data = town(request, hits, most=200)
    if not data:
        raise HTTPException(404, "Bei dieser Suche kennt die Karte keine Orte.")
    camp, key = session.get(Campaign, campaign_id), google_key(session)
    page = render(
        request,
        "street.html",
        page="campaign",
        c=view,
        street={k: data[k] for k in ("matches", "v", "url", "air")} | {"at": at, "key": bool(key)},
        door=get(camp.concept, camp.mode).door,
    )
    if key:  # only this page may show a window of Google
        page.headers["Content-Security-Policy"] = f"{HEADERS['Content-Security-Policy']}; frame-src https://www.google.com"
    return page


@router.get("/api/street/at/{lat}/{lon}")
def stand(lat: float, lon: float, request: Request, session: Session = Depends(get_session)) -> dict:
    """In front of a house: the corner of the town with its photos, where one stands and looks, and the addresses of Google for the same view."""
    if not (-85 < lat < 85 and -180 <= lon <= 180):
        raise HTTPException(404)
    point: Point = (lat, lon)
    found = _street(request).front(point)
    here, turn = found or (point, None)
    key, lang = google_key(session), language(request)
    return {"cell": cell_at(point), "stand": here, "turn": turn, "open": google(here, turn), "frame": google(here, turn, key, lang) if key else ""}


@router.get("/api/street/lines/{x}/{y}")
def lines(x: int, y: int, request: Request) -> Response:
    if not (0 <= x < 2**ZOOM and 0 <= y < 2**ZOOM):
        raise HTTPException(404)
    try:
        return Response(_street(request).lines(x, y), media_type="application/json", headers={"Cache-Control": "max-age=86400"})
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        raise HTTPException(502, "Die Karte antwortet gerade nicht.") from e


@router.get("/api/street/{x}/{y}")
def photos(x: int, y: int, request: Request) -> list[dict]:
    return _corner(x, y, _street(request).photos)


@router.get("/api/street/more/{x}/{y}")
def more(x: int, y: int, request: Request) -> list[dict]:
    """Only asked for where a match has no photo of the first kind."""
    return _corner(x, y, _street(request).more)


def _corner(x: int, y: int, ask: Callable[[int, int], list[dict]]) -> list[dict]:
    if not (0 <= x < CELL and 0 <= y < CELL):
        raise HTTPException(404)
    try:
        found = ask(x, y)
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise HTTPException(502, "Die Straßenfotos antworten gerade nicht.") from e
    return [{k: v for k, v in p.items() if k != "from"} for p in found]


@router.get("/api/street/{x}/{y}/{number}/{part}")
def picture(x: int, y: int, number: str, part: str, request: Request) -> Response:
    try:
        content, kind = _street(request).picture(x, y, number, part)
    except KeyError as e:
        raise HTTPException(404) from e
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, "Das Foto lädt gerade nicht.") from e
    return Response(content, media_type=kind, headers={"Cache-Control": "private, max-age=604800"})


@router.post("/settings/street")
def save_key(key: str = Form("", max_length=80), session: Session = Depends(get_session)):
    key = key.strip()
    if key and not KEY.fullmatch(key):
        return RedirectResponse("/settings?saved=no-key#streets", status_code=303)
    save_google_key(session, key)
    return RedirectResponse("/settings?saved=street#streets", status_code=303)
