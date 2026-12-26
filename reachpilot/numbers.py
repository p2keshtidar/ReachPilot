"""What works? Counted from the history: which way brings answers, which occasion, and how long people take.

Small numbers prove nothing. A way is called the best only after enough tries, and the counts always stand next to the share."""

import csv
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from sqlmodel import Session, select

from reachpilot.concepts import get
from reachpilot.desk import STATE_NAMES
from reachpilot.models import Campaign, Contact, Entry, Organisation, Track
from reachpilot.occasions import headline
from reachpilot.path import DONE, KEYS, next_step, person_of
from reachpilot.send.channels import safe_cell
from reachpilot.ways import DONE as GONE

ENOUGH = 5  # contacts before a share means anything
WEEKS = 8
_WAY = {"Brief verschickt": "letter", "Kontaktformular abgeschickt": "form", "E-Mail gesendet": "email"}
_WAY |= {"Nachricht über LinkedIn geschickt": "linkedin"}


@dataclass
class Line:
    key: str
    contacted: int = 0
    answered: int = 0
    won: int = 0
    days: list[int] = field(default_factory=list)

    @property
    def share(self) -> float:
        return self.answered / self.contacted if self.contacted else 0.0

    @property
    def usual_days(self) -> int | None:
        return round(median(self.days)) if self.days else None


@dataclass
class Numbers:
    ways: list[Line] = field(default_factory=list)
    occasions: list[Line] = field(default_factory=list)
    searches: list[tuple[Campaign, Line]] = field(default_factory=list)
    steps: list[tuple[str, int]] = field(default_factory=list)  # LinkedIn: how many got how far
    consents: int = 0
    weeks: list[tuple[date, int]] = field(default_factory=list)
    best: str = ""  # the way with the most answers, if there were enough tries
    total: Line = field(default_factory=lambda: Line("total"))


def _way(entry: Entry) -> str:
    if entry.kind == "call" and not entry.text.startswith("Nicht erreicht"):
        return "call"
    if entry.kind == "step" and entry.text == DONE["connect"]:
        return "linkedin"
    if entry.kind == "sent" and entry.text.startswith(GONE):  # one of the many other ways, see ways.py
        return entry.text.removeprefix(GONE)
    return _WAY.get(entry.text, "") if entry.kind == "sent" else ""


def _answer(entry: Entry) -> bool:
    if entry.kind in ("reply", "consent"):
        return True
    if entry.kind == "call":  # who speaks on the phone has answered
        return not entry.text.startswith("Nicht erreicht")
    return entry.kind == "state" and entry.text in (STATE_NAMES["answered"], STATE_NAMES["won"], STATE_NAMES["lost"])


def count(session: Session, today: date | None = None) -> Numbers:
    today = today or date.today()
    entries: dict[int, list[Entry]] = defaultdict(list)
    for e in session.exec(select(Entry).order_by(Entry.created_at, Entry.id)):
        entries[e.organisation_id].append(e)
    states = {t.organisation_id: t.state for t in session.exec(select(Track))}
    rows = session.exec(select(Organisation, Campaign).join(Campaign, Campaign.id == Organisation.campaign_id)).all()
    ways, occasions, searches = {}, {}, {}
    out, steps, weeks = Numbers(), Counter(), Counter()
    this_week = today - timedelta(days=today.weekday())
    for org, camp in rows:
        said = entries.get(org.id, [])
        done = {e.text for e in said if e.kind == "step"}
        reached = max((i for i, k in enumerate(KEYS) if DONE[k] in done), default=-1)
        for i in range(reached + 1):
            steps[KEYS[i]] += 1
        out.consents += any(e.kind == "consent" for e in said)
        first = next(((e, w) for e in said if (w := _way(e))), None)
        if not first and states.get(org.id, "open") != "open":  # set by hand, without saying how
            first = next(((e, "other") for e in said if e.kind == "state"), None)
        if not first:
            continue
        entry, way = first
        weeks[entry.created_at.date() - timedelta(days=entry.created_at.date().weekday())] += 1
        reply = next((e for e in said if e.created_at >= entry.created_at and _answer(e)), None)
        occasion = (json.loads(org.raw_json).get("occasion") or {}).get("kind", "none")
        for line in (
            ways.setdefault(way, Line(way)),
            occasions.setdefault(occasion, Line(occasion)),
            searches.setdefault(camp.id, (camp, Line(str(camp.id))))[1],
            out.total,
        ):
            line.contacted += 1
            line.won += states.get(org.id) == "won"
            if reply:
                line.answered += 1
                line.days.append((reply.created_at.date() - entry.created_at.date()).days)
    out.ways = sorted(ways.values(), key=lambda x: (-x.share, -x.contacted))
    out.occasions = sorted(occasions.values(), key=lambda x: (-x.share, -x.contacted))
    out.searches = sorted(searches.values(), key=lambda x: -x[1].contacted)[:10]
    out.steps = [(k, steps[k]) for k in KEYS] if steps else []
    out.weeks = [(w, weeks[w]) for w in (this_week - timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1))]
    tried = [x for x in out.ways if x.contacted >= ENOUGH and x.answered]
    out.best = tried[0].key if len([x for x in out.ways if x.contacted >= ENOUGH]) >= 2 and tried else ""
    return out


HEAD = ["Firma", "Ansprechperson", "Ort", "Adresse", "Telefon", "E-Mail", "Einwilligung", "Website", "Anlass", "Suche", "Stand", "Erster Kontakt"]
HEAD += ["Letzte Aktivität", "Nächster LinkedIn-Schritt", "Erinnerung", "Notizen", "Quelle"]
STEP_NAMES = {"find": "Person finden", "notice": "Beitrag kommentieren", "connect": "Vernetzen", "thanks": "Danken und fragen"}
STEP_NAMES |= {"ask": "Um Erlaubnis bitten", "offer": "Angebot schicken"}


def to_crm(session: Session, sender_id: int | None = None) -> str:
    """Everybody the user has dealt with, one line each, for a CRM such as HubSpot or Pipedrive."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(HEAD)
    rows = session.exec(
        select(Organisation, Campaign, Track)
        .join(Campaign, Campaign.id == Organisation.campaign_id)
        .join(Track, Track.organisation_id == Organisation.id)
        .order_by(Track.updated_at.desc())
    ).all()
    for org, camp, track in rows:
        if sender_id is not None and camp.sender_id != sender_id:
            continue
        if org.source == "find" and get(camp.concept, camp.mode).who == "person":  # somebody met on a dating site is no customer
            continue
        contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id).order_by(Contact.id)))
        first = {c.kind: c for c in reversed(contacts)}
        said = list(session.exec(select(Entry).where(Entry.organisation_id == org.id).order_by(Entry.created_at, Entry.id)))
        met = next((e for e in said if _way(e)), None)
        consent = next((e.text for e in reversed(said) if e.kind == "consent"), "")
        occasion = json.loads(org.raw_json).get("occasion")
        row = [org.name, person_of(contacts), org.city, *(first[k].value if k in first else "" for k in ("address", "phone", "email"))]
        row += [consent, org.website, headline(occasion) if occasion else "", camp.description, STATE_NAMES[track.state]]
        row += [met.created_at.date().isoformat() if met else "", said[-1].created_at.date().isoformat() if said else ""]
        row += [STEP_NAMES.get(next_step(session, org.id), ""), track.due, " | ".join(e.text for e in said if e.kind == "note")[:900], org.source_url]
        w.writerow([safe_cell(x) for x in row])
    return "﻿" + out.getvalue()
