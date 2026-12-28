"""The flight over the real town: one page, and the squares of the map it draws."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from reachpilot.city import ZOOM
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.models import Campaign
from reachpilot.ui import render, town
from reachpilot.views import campaign_view

router = APIRouter()


@router.get("/campaigns/{campaign_id}/city", response_class=HTMLResponse)
def city(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    view = campaign_view(session, campaign_id)
    hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
    wanted = [int(x) for x in request.query_params.get("round", "").split(",") if x.isdigit()]  # a planned round of visits, in its order
    data = town(request, hits, wanted)
    if not data:
        raise HTTPException(404, "Bei dieser Suche kennt die Karte keine Orte.")
    camp = session.get(Campaign, campaign_id)
    photos = request.app.state.services.street is not None
    return render(request, "city.html", page="campaign", c=view, city=data, door=get(camp.concept, camp.mode).door, street_photos=photos)


@router.get("/api/city/{x}/{y}")
def square(x: int, y: int, request: Request) -> Response:
    source = request.app.state.services.city
    if source is None or not (0 <= x < 2**ZOOM and 0 <= y < 2**ZOOM):
        raise HTTPException(404)
    try:
        return Response(source.square(x, y), media_type="application/json", headers={"Cache-Control": "max-age=86400"})
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        raise HTTPException(502, "Die Karte antwortet gerade nicht.") from e
