"""Pages for everything after the search: today, calls, comparison, letters and printed notices."""

from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from reachpilot.api_desk import letter_for, sender
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.desk import desk, follow_up
from reachpilot.geo import at_postcode, at_town, km_between
from reachpilot.hours import holidays, is_open
from reachpilot.models import Campaign, Organisation, Post
from reachpilot.numbers import count
from reachpilot.path import next_step, plan
from reachpilot.quotes import group_size, quotes_for
from reachpilot.send.policy import advice
from reachpilot.tour import WAYS, Stop, Tour, centre_of, gpx, point_of
from reachpilot.tour import plan as round_trip
from reachpilot.ui import render
from reachpilot.views import campaign_view
from reachpilot.ways import done as ways_gone
from reachpilot.ways import for_match

router = APIRouter()


@router.get("/today", response_class=HTMLResponse)
def today(request: Request, session: Session = Depends(get_session)):
    d = desk(session)
    texts, on_the_way, other = {}, {}, {}
    for x in d.due:
        me = sender(request, session, x.campaign)
        if step := next((s for s in plan(session, x.org, x.campaign, me) if s.state == "now"), None) if next_step(session, x.org.id) else None:
            on_the_way[x.org.id] = step
        elif x.track.state == "contacted":
            if x.org.source == "find":  # its own page has the words that fit
                continue
            texts[x.org.id] = follow_up(session, x.org, "\n".join(me.signature))
            gone = ways_gone(session, x.org.id)
            other[x.org.id] = [w for w in for_match(session, x.org, x.campaign, me) if w.id not in gone][:3]
    later = (date.today() + timedelta(days=3)).isoformat()
    return render(
        request,
        "today.html",
        page="today",
        d=d,
        week=d.week(date.today()),
        texts=texts,
        on_the_way=on_the_way,
        other=other,
        day=date.today(),
        later=later,
    )


@router.get("/numbers", response_class=HTMLResponse)
def numbers(request: Request, session: Session = Depends(get_session)):
    """Which way brings answers, counted from the history."""
    return render(request, "numbers.html", page="today", n=count(session))


@router.get("/campaigns/{campaign_id}/calls", response_class=HTMLResponse)
def calls(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """One organisation at a time, best match first. Those already contacted do not come up again."""
    view = campaign_view(session, campaign_id)
    camp = session.get(Campaign, campaign_id)
    reachable = [o for o in view["organisations"] if any(c["kind"] == "phone" for c in o["contacts"]) and not (o["fit"] or {}).get("rejected")]
    skipped = {int(x) for x in request.query_params.get("skip", "").split(",") if x.isdigit()}
    open_ = [o for o in reachable if o["track"] == "open" and o["id"] not in skipped and (not o["due"] or o["due"] <= date.today().isoformat())]
    at = datetime.now()  # whoever can pick up the phone comes first; inside the three groups the best match stays in front
    open_.sort(key=lambda o: {True: 0, None: 1, False: 2}[is_open(o["hours"], at)])
    now = open_[0] if open_ else None
    concept = get(camp.concept, camp.mode)
    skip = ",".join(str(x) for x in sorted(skipped | ({now["id"]} if now else set())))
    hint = advice(camp.mode, concept.who, "call")
    return render(
        request, "calls.html", page="campaign", c=view, o=now, left=len(open_), total=len(reachable), skip=skip, hint=hint, door=concept.door
    )


def _workday(after: date) -> date:
    day = after + timedelta(days=1)
    while day.weekday() > 4 or day in holidays(day.year) or (day.month, day.day) in ((12, 24), (12, 31)):
        day += timedelta(days=1)
    return day


def _tour(session: Session, campaign_id: int, asked) -> dict:
    """The round of visits as the address of the page describes it. Everything has a sensible value, so that one click is enough."""
    view = campaign_view(session, campaign_id)
    number = lambda key, usual, low, high: min(max(int(v), low), high) if (v := asked.get(key, "")).isdigit() and len(v) < 5 else usual  # noqa: E731
    without = {int(x) for x in asked.getlist("without") if x.isdigit()}
    able = [o for o in view["organisations"] if o["place"] and point_of(o["place"]) and not (o["fit"] or {}).get("rejected")]
    able = [o for o in able if o["track"] in ("open", "contacted", "answered")]
    if not able:
        raise HTTPException(404, "Bei dieser Suche kennt die Karte keine Orte für eine Besuchsrunde.")
    typed = asked.get("start", "").strip()[:80]
    chosen = [o for o in able if o["id"] not in without][: number("many", 6, 2, 12)]
    start = (at_postcode(typed) or at_town(typed) or ())[:2] if typed else ()
    begin = start or centre_of(able[0]["place"])
    points = [point_of(o["place"]) for o in chosen]
    far = max((km_between(*begin, *p) for p in points), default=0)
    way = asked.get("way") if asked.get("way") in WAYS else "walk" if far < 1.6 else "bike" if far < 7 else "car"
    stay = number("stay", 10, 5, 120)
    try:
        clocks = [time.fromisoformat(asked.get("at", "")).replace(second=0, microsecond=0, tzinfo=None)]
    except ValueError:
        clocks = [time(10), time(14), time(17)]  # restaurants open their doors in the evening
    try:
        wanted = date.fromisoformat(asked.get("day", ""))
    except ValueError:
        wanted = None

    def on(day: date) -> Tour:
        rounds = []
        for clock in clocks:
            stops = [Stop(o["id"], o["name"], p, o["hours"]) for o, p in zip(chosen, points, strict=True)]
            rounds.append(round_trip(begin, stops, datetime.combine(day, clock), way, stay))
        return min(rounds, key=lambda t: t.shut)

    days = [_workday(date.today())]
    while len(days) < 5:
        days.append(_workday(days[-1]))
    trip = better = None
    if chosen:  # without a wish it is the next day on which the fewest doors are closed
        tours = {d: on(d) for d in days}
        best = min(days, key=lambda d: tours[d].shut)
        trip = on(wanted) if wanted else tours[best]
        better = best if tours[best].shut < trip.shut else None
    when = trip.begin if trip else datetime.combine(wanted or days[0], clocks[0])

    def address(day: str = "") -> str:
        kept = [(k, v) for k, v in asked.multi_items() if k not in ("without", "lang", *(["day"] if day else []))]
        return urlencode([*kept, *([("day", day)] if day else []), *(("without", x) for x in sorted(without))])

    return {
        "c": view,
        "tour": trip,
        "better": better,
        "orgs": {o["id"]: o for o in chosen},
        "when": when,
        "stay": stay,
        "many": len(chosen),
        "able": len(able),
        "without": sorted(without),
        "start": typed if start else able[0]["place"].get("from", ""),
        "unknown": typed if typed and not start else "",
        "ways": list(WAYS),
        "way": way,
        "query": address(),
        "query_better": address(better.isoformat()) if better else "",
    }


@router.get("/campaigns/{campaign_id}/tour", response_class=HTMLResponse)
def tour(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """Several matches in one round: a good order, the way, and who is open on arrival."""
    found = _tour(session, campaign_id, request.query_params)
    camp = session.get(Campaign, campaign_id)
    concept = get(camp.concept, camp.mode)
    return render(request, "tour.html", page="campaign", k=concept, door=concept.door, **found)


@router.get("/campaigns/{campaign_id}/tour.gpx")
def tour_gpx(campaign_id: int, request: Request, session: Session = Depends(get_session)) -> Response:
    found = _tour(session, campaign_id, request.query_params)
    if not found["tour"]:
        raise HTTPException(404, "In dieser Runde ist kein Halt mehr übrig.")
    headers = {"Content-Disposition": f'attachment; filename="besuche-{campaign_id}.gpx"'}
    return Response(gpx(found["tour"], found["c"]["description"][:80]), media_type="application/gpx+xml", headers=headers)


@router.get("/compare", response_class=HTMLResponse)
def compare(request: Request, session: Session = Depends(get_session)):
    most = None if "all" in request.query_params else 4  # the online demo builds one page with everybody
    ids = [int(x) for x in request.query_params.getlist("id") if x.isdigit()][:most]
    first = session.get(Organisation, ids[0]) if ids else None
    if first is None or len(ids) < 2:
        raise HTTPException(404, "Wähle zwei bis vier Treffer zum Vergleichen aus.")
    view = campaign_view(session, first.campaign_id)
    orgs = [o for o in view["organisations"] if o["id"] in ids]
    wanted = list(dict.fromkeys(k["text"] for o in orgs for k in (o["fit"] or {}).get("criteria", [])))
    checks = {o["id"]: {k["text"]: k for k in (o["fit"] or {}).get("criteria", [])} for o in orgs}
    camp = session.get(Campaign, first.campaign_id)
    return render(request, "compare.html", page="campaign", c=view, orgs=orgs, wanted=wanted, checks=checks, door=get(camp.concept, camp.mode).door)


@router.get("/campaigns/{campaign_id}/answers", response_class=HTMLResponse)
def answers(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """All replies to one search side by side, with prices for the whole group."""
    camp, view = session.get(Campaign, campaign_id), campaign_view(session, campaign_id)
    typed, profile = request.query_params.get("people", ""), view["profile"]
    said = " ".join([camp.description, *(profile.get("must_have") or []), profile.get("details") or ""])
    people = int(typed) if typed.isdigit() and 0 < int(typed) <= 5000 else group_size(said)
    found = quotes_for(session, campaign_id, people)
    totals = [q.total for q in found if q.total and q.kind != "decline"]
    extra = {"cheapest": min(totals, default=0), "dearest": max((q.total for q in found if q.total), default=1), "priced": len(totals)}
    extra |= {"people": people, "ask_people": any(a.per == "person" for q in found for a in q.amounts)}
    concept = get(camp.concept, camp.mode)
    return render(request, "answers.html", page="campaign", c=view, quotes=found, k=concept, door=concept.door, **extra)


@router.get("/orgs/{org_id}/letter", response_class=HTMLResponse)
def letter(org_id: int, request: Request, session: Session = Depends(get_session)):
    item = letter_for(request, session, org_id)
    return render(request, "letter.html", letters=[(org_id, item)], back=f"/orgs/{org_id}")


@router.get("/campaigns/{campaign_id}/letters", response_class=HTMLResponse)
def letters(campaign_id: int, request: Request, new: int = 0, session: Session = Depends(get_session)):
    """All letters of a search that have an address and were not sent yet, one per page. new: only for firms the customer has not got yet."""
    camp, out = session.get(Campaign, campaign_id), []
    for o in campaign_view(session, campaign_id)["organisations"]:
        if (o["fit"] or {}).get("rejected") or (new and o["found"] <= camp.delivered):
            continue
        if o["message"] and o["message"]["body"] and o["track"] == "open" and any(c["kind"] == "address" for c in o["contacts"]):
            out.append((o["id"], letter_for(request, session, o["id"])))
    if not out:
        raise HTTPException(404, "Es gibt noch keinen Brief mit vollständiger Adresse.")
    return render(request, "letter.html", letters=out, back=f"/campaigns/{campaign_id}")


@router.get("/posts/{post_id}/print", response_class=HTMLResponse)
def notice(post_id: int, request: Request, session: Session = Depends(get_session)):
    post = session.get(Post, post_id)
    if post is None:
        raise HTTPException(404)
    first, _, rest = post.text.partition("\n")
    head = first if rest.strip() and len(first) <= 80 else post.topic
    me = sender(request, session)
    return render(
        request,
        "notice.html",
        head=head.rstrip(".:"),
        text=rest.strip() if head == first else post.text,
        me=me,
        back=f"/campaigns/{post.campaign_id}",
    )
