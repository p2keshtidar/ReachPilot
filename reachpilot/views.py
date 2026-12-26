"""What the pages and the API show about a search. Everything is read in a few queries, however many matches there are."""

import json
import math
import re
from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlmodel import Session, func, select

from reachpilot.accounts import known_at
from reachpilot.concepts import get
from reachpilot.food import on_the_menu
from reachpilot.hours import read
from reachpilot.models import Campaign, Contact, Feedback, FitResult, Message, Organisation, Post, Research, Score, Track
from reachpilot.occasions import headline, lines
from reachpilot.path import linkedin_link, person_of
from reachpilot.profile import TargetProfile

_TECHNICAL = re.compile(r"Inhaltlich ähnlich|In deiner Region|Kontaktadresse vorhanden|\d+ ?% deiner")  # true, but no help in a list


def _by_org(session: Session, table: type, campaign_id: int) -> dict[int, list]:
    rows = session.exec(
        select(table).join(Organisation, Organisation.id == table.organisation_id).where(Organisation.campaign_id == campaign_id).order_by(table.id)
    )
    out: dict[int, list] = defaultdict(list)
    for row in rows:
        out[row.organisation_id].append(row)
    return out


def _elsewhere(session: Session, campaign_id: int, orgs: list[Organisation]) -> dict[int, dict]:
    """The same organisation in another search, if the user already got in touch there."""
    keys = {o.dedupe_key for o in orgs}
    rows = session.exec(
        select(Organisation, Track, Campaign)
        .join(Track, Track.organisation_id == Organisation.id)
        .join(Campaign, Campaign.id == Organisation.campaign_id)
        .where(Organisation.campaign_id != campaign_id, Track.state != "open", Organisation.dedupe_key.in_(keys))
    ).all()
    seen = {org.dedupe_key: {"org": org.id, "campaign": camp.description, "state": t.state} for org, t, camp in rows}
    return {o.id: seen[o.dedupe_key] for o in orgs if o.dedupe_key in seen}


def _about(summary: str) -> str:
    """One sentence on who they are. Small models sometimes return a heading instead: "Facts about Trattoria Sole:"."""
    text = summary.strip()
    return "" if text.endswith(":") or text.startswith("Facts about") or len(text.split()) < 4 else text


SEATS = re.compile(r"Platz für \d")


def proof_of(checks: list[dict]) -> int:
    """2: everything asked for is proven, 1: a part of it, 0: nothing. How many people fit in is seldom written anywhere, so it does not decide."""
    asked = [k["verdict"] in ("yes", "likely") for k in checks if not SEATS.match(k["text"])]
    return 2 if all(asked) else int(any(asked))


def campaign_view(session: Session, campaign_id: int) -> dict:
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        raise HTTPException(404, "Kampagne nicht gefunden")
    tables = {t: _by_org(session, t, campaign_id) for t in (Score, Research, Message, FitResult, Feedback, Contact, Track)}

    def first(table: type, org_id: int):
        return next(iter(tables[table].get(org_id, [])), None)

    found = list(session.exec(select(Organisation).where(Organisation.campaign_id == campaign_id, Organisation.source != "find")))
    known, concept = known_at(session, [(o.id, o.name, o.city) for o in found]), get(camp.concept, camp.mode)
    firms = camp.mode != "job_application" and concept.who in ("company", "group")
    other = _elsewhere(session, campaign_id, found)
    orgs = []
    for org in found:
        score, res, msg, fit, track = (first(t, org.id) for t in (Score, Research, Message, FitResult, Track))
        thumbs = tables[Feedback].get(org.id)
        orgs.append(
            {
                "id": org.id,
                "name": org.name,
                "city": org.city,
                "website": org.website,
                "title": org.title,
                "found": org.found,
                "source": org.source,
                "source_url": org.source_url,
                "place": (raw := json.loads(org.raw_json)).get("_place"),
                "hours": read(raw.get("opening_hours") or ""),
                "hours_text": raw.get("opening_hours") or "",
                "occasion": raw["occasion"] | {"lines": lines(raw["occasion"]), "text": headline(raw["occasion"])} if raw.get("occasion") else None,
                "size": raw.get("size", "") if raw.get("occasion") else "",
                "asked": raw.get("asked", []),
                "menu": (on_the_menu(raw), on_the_menu(raw, english=True)) if raw.get("cuisine") else ("", ""),
                "score": round(score.value, 4) if score else 0.0,
                "reasons": (reasons := json.loads(score.reasons_json) if score else []),
                "why": [r for r in reasons if not _TECHNICAL.match(r)][:2],
                "fit": json.loads(fit.data_json) if fit and fit.data_json else None,
                "track": track.state if track else "open",
                "due": track.due if track else "",
                "elsewhere": other.get(org.id),
                "research_status": res.status if res else None,
                "research_reason": res.reason if res else "",
                "facts": json.loads(res.facts_json) if res else {},
                "research_sources": json.loads(res.sources_json) if res else [],
                "contacts": [c.model_dump() for c in tables[Contact].get(org.id, [])],
                "knows": known[org.id],
                "linkedin": linkedin_link(org.name, person_of(tables[Contact].get(org.id, [])), concept.roles) if firms else "",
                "message": msg.model_dump(mode="json") if msg else None,
                "feedback": thumbs[-1].label if thumbs else None,
            }
        )
    radius = json.loads(camp.profile_json or "{}").get("radius_km") or 25
    for o in orgs:
        o["about"] = _about(o["facts"].get("summary", "")) or (o["fit"] or {}).get("reason", "")
        checks, km = (o["fit"] or {}).get("criteria", []), (o["place"] or {}).get("km")
        o["proof"] = proof_of(checks)
        o["must"] = round(sum({"yes": 1.0, "likely": 0.7}.get(k["verdict"], 0.0) for k in checks) / len(checks), 2) if checks else 0.0
        o["wish"] = (o["fit"] or {}).get("wishes", 0.0)
        o["near"] = round(1 - min(km / max(radius, 1), 1.0), 2) if km is not None else 0.0
    orgs.sort(key=lambda o: (o["proof"], o["score"]), reverse=True)  # first those that show what was asked for
    checked = next((o["fit"]["criteria"] for o in orgs if (o["fit"] or {}).get("criteria")), [])
    wanted = [k["text"] for k in checked if not SEATS.match(k["text"])]
    whole, profile = camp.model_dump(mode="json", exclude={"csv_text"}), json.loads(camp.profile_json or "{}")
    met = Counter(n["text"] for o in orgs for n in (o["fit"] or {}).get("nice", []))
    own = TargetProfile.model_validate(profile).own_wishes() if "nice_to_have" in profile else []  # a posting plan has a profile of its own
    wished = [{"text": w, "met": met[w]} for w in own if met[w] or camp.mode == "job_application"]  # "Homeoffice" in no posting is worth knowing too
    return {**whole, "profile": profile, "organisations": orgs, "wanted": wanted, "wished": wished}


def finds_of(session: Session, campaign_id: int, org_id: int | None = None) -> list[dict]:
    """What the user found on other sites, newest first. Kept apart from the matches: letters, reports and the model never see these people."""
    rows = session.exec(
        select(Organisation, Track, Message)
        .join(Track, Track.organisation_id == Organisation.id, isouter=True)
        .join(Message, Message.organisation_id == Organisation.id, isouter=True)
        .where(Organisation.campaign_id == campaign_id, Organisation.source == "find", *([Organisation.id == org_id] if org_id else []))
        .order_by(Organisation.id.desc())
    )
    return [
        {"id": o.id, "name": o.name, "firm": o.title, "url": o.source_url, "site": json.loads(o.raw_json).get("site", "")}
        | {"track": t.state if t else "open", "due": t.due if t else "", "message": m.model_dump(mode="json") if m else None}
        for o, t, m in rows
    ]


def progress_of(session: Session, ids: list[int]) -> dict[int, dict[str, int]]:
    """For the list of searches: how many matches, and how far the user got with them."""
    out: dict[int, dict[str, int]] = {i: {} for i in ids}
    of = Organisation.campaign_id
    for campaign_id, n in session.exec(select(of, func.count()).where(of.in_(ids)).group_by(of)):
        out[campaign_id]["matches"] = n
    states = select(of, Track.state, func.count()).join(Track, Track.organisation_id == Organisation.id).where(of.in_(ids))
    for campaign_id, state, n in session.exec(states.group_by(of, Track.state)):
        out[campaign_id][state] = n
    posts = select(Post.campaign_id, Post.status, func.count()).where(Post.campaign_id.in_(ids))
    for campaign_id, status, n in session.exec(posts.group_by(Post.campaign_id, Post.status)):
        out[campaign_id]["posts"] = out[campaign_id].get("posts", 0) + n
        if status == "published":
            out[campaign_id]["published"] = n
    return out


def radar(orgs: list[dict], size: int = 320) -> dict | None:
    """Matches around the place searched for, drawn from distance and direction. No map service learns what the user looks for."""
    placed = [o for o in orgs if o["place"] and o["place"].get("km") is not None]
    if len(placed) < 3:
        return None
    centre = max({o["place"]["from"] for o in placed}, key=lambda name: sum(o["place"]["from"] == name for o in placed))
    placed = [o for o in placed if o["place"]["from"] == centre]
    far = max(o["place"]["km"] for o in placed) or 1
    ring = next(x for x in (0.5, 1, 2, 5, 10, 25, 50, 100, 1000) if x * 3 >= far)
    outer, middle = size / 2 - 22, size / 2
    dots = []
    for rank, o in enumerate(orgs, 1):
        if o not in placed:
            continue
        r = outer * math.sqrt(min(o["place"]["km"] / (ring * 3), 1))  # the root gives the crowded centre more room
        angle = math.radians(o["place"]["deg"])
        dots.append(
            {
                "id": o["id"],
                "rank": rank,
                "name": o["name"],
                "km": o["place"]["km"],
                "good": o["score"] >= 0.6,
                "x": round(middle + r * math.sin(angle), 1),
                "y": round(middle - r * math.cos(angle), 1),
            }
        )
    rings = [{"r": round(outer * math.sqrt(i / 3), 1), "km": f"{ring * i:g}".replace(".", ",")} for i in (1, 2, 3)]

    def covered(deg: int) -> int:
        """How many matches the three labels would hide in this direction."""
        at = [(middle + x["r"] * math.sin(math.radians(deg)), middle - x["r"] * math.cos(math.radians(deg))) for x in rings]
        return sum(abs(d["x"] - x) < 30 and abs(d["y"] - y) < 19 for x, y in at for d in dots)

    clear = math.radians(min((180, 150, 210, 120, 240, 90, 270, 60, 300, 30, 330, 0), key=covered))
    for x in rings:
        x |= {"x": round(middle + x["r"] * math.sin(clear), 1), "y": round(middle - x["r"] * math.cos(clear), 1)}
    return {
        "size": size,
        "middle": middle,
        "far": ring * 3,
        "outer": outer,
        "from": centre,
        "rings": rings,
        "dots": dots[::-1],
    }  # the best match is drawn last, on top
