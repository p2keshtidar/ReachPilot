"""Pages for everything after the search: today, calls, comparison, letters and printed notices."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from reachpilot.api_desk import letter_for, sender
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.desk import desk, follow_up
from reachpilot.models import Campaign, Organisation, Post
from reachpilot.numbers import count
from reachpilot.path import next_step, plan
from reachpilot.quotes import group_size, quotes_for
from reachpilot.send.policy import advice
from reachpilot.ui import render
from reachpilot.views import campaign_view

router = APIRouter()


@router.get("/today", response_class=HTMLResponse)
def today(request: Request, session: Session = Depends(get_session)):
    d = desk(session)
    texts, on_the_way = {}, {}
    for x in d.due:
        me = sender(request, session, x.campaign)
        if step := next((s for s in plan(session, x.org, x.campaign, me) if s.state == "now"), None) if next_step(session, x.org.id) else None:
            on_the_way[x.org.id] = step
        elif x.track.state == "contacted":
            texts[x.org.id] = follow_up(session, x.org, "\n".join(me.signature))
    later = (date.today() + timedelta(days=3)).isoformat()
    return render(request, "today.html", page="today", d=d, texts=texts, on_the_way=on_the_way, day=date.today(), later=later)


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
    now = open_[0] if open_ else None
    concept = get(camp.concept, camp.mode)
    skip = ",".join(str(x) for x in sorted(skipped | ({now["id"]} if now else set())))
    hint = advice(camp.mode, concept.who, "call")
    return render(
        request, "calls.html", page="campaign", c=view, o=now, left=len(open_), total=len(reachable), skip=skip, hint=hint, door=concept.door
    )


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
def letters(campaign_id: int, request: Request, session: Session = Depends(get_session)):
    """All letters of a search that have an address and were not sent yet, one per page."""
    out = []
    for o in campaign_view(session, campaign_id)["organisations"]:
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
