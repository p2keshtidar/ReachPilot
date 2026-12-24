"""The flight over the real town: one page, and the squares of the map it draws."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from reachpilot.city import ZOOM, tile_at
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.models import Campaign
from reachpilot.said import speaker
from reachpilot.tour import centre_of, point_of
from reachpilot.ui import language, render, templates
from reachpilot.views import campaign_view

router = APIRouter()
MOST = 24


@router.get("/campaigns/{campaign_id}/city", response_class=HTMLResponse)
def city(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    view = campaign_view(session, campaign_id)
    hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
    placed = [(rank, o, point_of(o["place"])) for rank, o in enumerate(hits, 1) if o["place"]]
    only = getattr(request.app.state.services.city, "only", None)  # the demo brings just the middle of its town
    placed = [x for x in placed if x[2] and (only is None or "{}-{}".format(*tile_at(x[2])) in only)][:MOST]
    if not placed:
        raise HTTPException(404, "Bei dieser Suche kennt die Karte keine Orte.")
    wanted = [int(x) for x in request.query_params.get("round", "").split(",") if x.isdigit()]  # a planned round of visits, in its order
    if in_round := sorted((x for x in placed if x[1]["id"] in wanted), key=lambda x: wanted.index(x[1]["id"])):
        placed = in_round
    camp, own, comma = session.get(Campaign, campaign_id), speaker(language(request)), "," if language(request) == "de" else "."
    matches = []
    for rank, o, point in placed:
        far = f"{o['place']['km']:g} km".replace(".", comma) if o["place"].get("km") is not None else ""
        sub = ", ".join(x for x in (o["title"], o["city"], far) if x)
        why = own((o["why"] or [o["about"]])[0] or "")[:170]
        matches.append({"id": o["id"], "rank": rank, "name": o["name"], "sub": sub, "why": why, "href": f"/orgs/{o['id']}", "point": point})
    data = {
        "start": centre_of(placed[0][1]["place"]) or placed[0][2],
        "matches": matches,
        "url": "/api/city/{x}/{y}",
        "v": templates.env.globals["static_version"],
        "only": only,
    }
    return render(request, "city.html", page="campaign", c=view, city=data, door=get(camp.concept, camp.mode).door)


@router.get("/api/city/{x}/{y}")
def square(x: int, y: int, request: Request) -> Response:
    source = request.app.state.services.city
    if source is None or not (0 <= x < 2**ZOOM and 0 <= y < 2**ZOOM):
        raise HTTPException(404)
    try:
        return Response(source.square(x, y), media_type="application/json", headers={"Cache-Control": "max-age=86400"})
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        raise HTTPException(502, "Die Karte antwortet gerade nicht.") from e
