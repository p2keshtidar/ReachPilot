"""JSON API for everything after the search: notes, reminders, calls, replies, letters, export and backup."""

import csv
import io
import re
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from reachpilot import watch
from reachpilot.agent.comment import comment_on, suggestions
from reachpilot.agent.rewrite import rewrite
from reachpilot.concepts import get
from reachpilot.db import get_session
from reachpilot.desk import STATE_NAMES, block, note, set_due, set_state, track_of, workday
from reachpilot.firm import sender_of
from reachpilot.letters import build, to_docx
from reachpilot.llm.base import LLMError
from reachpilot.me import Me, load_me, save_me
from reachpilot.models import Blocked, Campaign, Contact, Entry, Message, Organisation
from reachpilot.numbers import to_crm
from reachpilot.path import allow, begin, consent_of, finish, person_of, set_person
from reachpilot.people import hello, with_titles
from reachpilot.replies import Reply, read_reply
from reachpilot.send.channels import safe_cell
from reachpilot.views import campaign_view
from reachpilot.ways import take, ways

router = APIRouter(prefix="/api")


def find_org(session: Session, org_id: int) -> Organisation:
    org = session.get(Organisation, org_id)
    if org is None:
        raise HTTPException(404, "Diesen Treffer gibt es nicht mehr.")
    return org


def sender(request: Request, session: Session, camp: Campaign | None = None) -> Me:
    """Who writes: the company a search belongs to, or the user as a private person."""
    name = request.app.state.services.sender_name
    return sender_of(session, camp, name) if camp else load_me(session, name)


class TrackIn(BaseModel):
    state: Literal["open", "contacted", "answered", "won", "lost"] | None = None
    due: date | Literal[""] | None = None
    via: Literal["letter", "form", "linkedin"] | None = None  # how the user got in touch, for the history


VIA = {"letter": "Brief verschickt", "form": "Kontaktformular abgeschickt", "linkedin": "Nachricht über LinkedIn geschickt"}


@router.put("/orgs/{org_id}/track")
def track(org_id: int, data: TrackIn, session: Session = Depends(get_session)) -> dict:
    org = find_org(session, org_id)
    if data.via:
        note(session, org_id, "sent", VIA[data.via])
    if data.state is not None:
        set_state(session, org, data.state)
    if data.due is not None:
        set_due(session, org_id, data.due.isoformat() if data.due else "")
    session.commit()
    row = track_of(session, org_id)
    return {"state": row.state, "due": row.due}


class WayIn(BaseModel):
    way: str = Field(max_length=40)


@router.post("/orgs/{org_id}/way")
def go_a_way(org_id: int, data: WayIn, session: Session = Depends(get_session)) -> dict:
    """The user dropped in, sent a postcard, asked for an introduction: note it and ask again after a while."""
    org = find_org(session, org_id)
    way = next((w for w in ways() if w.id == data.way), None)
    if way is None:
        raise HTTPException(404, "Diesen Weg gibt es nicht.")
    due = take(session, org, way)
    session.commit()
    return {"state": track_of(session, org_id).state, "due": due}


class VisitsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=12)
    day: date


@router.post("/visits")
def remember_visits(data: VisitsIn, session: Session = Depends(get_session)) -> dict:
    """A planned round shows up under "Today" on its day."""
    for org in [find_org(session, i) for i in data.ids]:
        set_due(session, org.id, data.day.isoformat())
    session.commit()
    return {"remembered": len(data.ids)}


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/orgs/{org_id}/notes", status_code=201)
def add_note(org_id: int, data: NoteIn, session: Session = Depends(get_session)) -> dict:
    find_org(session, org_id)
    if not data.text.strip():
        raise HTTPException(422, "Die Notiz ist leer.")
    entry = note(session, org_id, "note", data.text)
    session.commit()
    return {"id": entry.id}


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: int, session: Session = Depends(get_session)) -> dict:
    entry = session.get(Entry, entry_id)
    if entry is None:
        raise HTTPException(404)
    session.delete(entry)
    session.commit()
    return {"deleted": entry_id}


CALLS = {"interested": "Angerufen: interessiert", "declined": "Angerufen: kein Interesse", "later": "Angerufen: später", "missed": "Nicht erreicht"}


class CallIn(BaseModel):
    outcome: Literal["interested", "declined", "later", "missed"]
    note: str = Field("", max_length=4000)
    due: date | None = None


@router.post("/orgs/{org_id}/call")
def call(org_id: int, data: CallIn, session: Session = Depends(get_session)) -> dict:
    """One click after a call files the result and sets the next reminder."""
    org = find_org(session, org_id)
    words = data.note.strip()
    note(session, org_id, "call", CALLS[data.outcome] + (f". {words}" if words else ""))
    state = {"interested": "answered", "declined": "lost", "later": "contacted"}.get(data.outcome)
    if state:
        set_state(session, org, state)
    days = {"interested": 1, "later": 7, "missed": 1}.get(data.outcome)
    if days:
        set_due(session, org_id, (data.due or workday(date.today() + timedelta(days=days))).isoformat())
    session.commit()
    row = track_of(session, org_id)
    return {"state": row.state, "due": row.due}


class StepIn(BaseModel):
    key: Literal["find", "notice", "connect", "thanks", "ask", "offer"]


@router.post("/orgs/{org_id}/step")
def step(org_id: int, data: StepIn, session: Session = Depends(get_session)) -> dict:
    """One step on LinkedIn is done. An offer needs a documented yes, whoever clicks."""
    org = find_org(session, org_id)
    if data.key == "offer" and not consent_of(session, org_id):
        raise HTTPException(409, "Für ein Angebot brauchst du zuerst ein Ja. Halte es bei „Um Erlaubnis bitten“ fest, oder schick einen Brief.")
    finish(session, org, data.key)
    session.commit()
    row = track_of(session, org_id)
    return {"state": row.state, "due": row.due}


class ConsentIn(BaseModel):
    words: str = Field(min_length=2, max_length=600)
    way: Literal["LinkedIn", "Xing", "E-Mail", "Telefon", "Gespräch"] = "LinkedIn"


@router.post("/orgs/{org_id}/consent", status_code=201)
def consent(org_id: int, data: ConsentIn, session: Session = Depends(get_session)) -> dict:
    org = find_org(session, org_id)
    if not data.words.strip():
        raise HTTPException(422, "Schreib auf, was genau gesagt wurde.")
    text = allow(session, org, data.words, data.way)
    session.commit()
    return {"consent": text}


class PersonIn(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    role: str = Field("", max_length=80)


@router.put("/orgs/{org_id}/person")
def person(org_id: int, data: PersonIn, session: Session = Depends(get_session)) -> dict:
    """Who should read the message. The greeting changes with it, also in a text that is written already."""
    org = find_org(session, org_id)
    value = set_person(session, org, data.name, data.role)
    msg = session.exec(select(Message).where(Message.organisation_id == org_id)).first()
    if msg and msg.status != "sent":
        msg.body = re.sub(r"\AGuten Tag[^\n]*,", hello(data.name.strip()), msg.body)
        msg.form_text = re.sub(r"\AGuten Tag[^\n]*,", hello(data.name.strip()), msg.form_text)
        session.add(msg)
    session.commit()
    return {"person": value}


class PostIn(BaseModel):
    post: str = Field(min_length=1, max_length=6000)
    model: bool = False  # also ask the language model, which takes a while


@router.post("/comment")
def comment(data: PostIn, request: Request) -> dict:
    """Comments on a post the user pasted. ReachPilot itself never opens LinkedIn."""
    try:
        first = suggestions(data.post)
    except LLMError as e:
        raise HTTPException(422, str(e)) from e
    if not data.model:
        return {"texts": first}
    own = comment_on(data.post, request.app.state.services.llm)
    return {"texts": [own] if own else []}


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


@router.post("/orgs/{org_id}/reply")
def reply(org_id: int, data: ReplyIn, request: Request, session: Session = Depends(get_session)) -> Reply:
    """Files a reply and says what is in it. A yes or no is only suggested: the user decides."""
    org = find_org(session, org_id)
    if not data.text.strip():
        raise HTTPException(422, "Füge zuerst die Antwort ein.")
    camp = session.get(Campaign, org.campaign_id)
    me = sender(request, session, camp)
    found = read_reply(data.text, camp.mode, "\n".join(me.signature), get(camp.concept, camp.mode).who in ("company", "group"))
    note(session, org_id, "reply", data.text)
    if found.kind not in ("received", "away") and track_of(session, org_id).state in ("open", "contacted"):
        set_state(session, org, "answered")
    if found.due:
        set_due(session, org_id, found.due)
    session.commit()
    return found


@router.get("/orgs/{org_id}/appointment.ics", response_class=PlainTextResponse)
def appointment(org_id: int, at: str, session: Session = Depends(get_session)) -> PlainTextResponse:
    org = find_org(session, org_id)
    try:
        start = datetime.fromisoformat(at)
    except ValueError as e:
        raise HTTPException(422, "Kein gültiges Datum") from e
    if "T" in at:
        when = [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + timedelta(hours=1):%Y%m%dT%H%M%S}"]
    else:
        when = [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}"]
    from reachpilot.social import calendar

    place = session.exec(select(Contact).where(Contact.organisation_id == org_id, Contact.kind == "address")).first()
    where = place.value if place else org.city
    text = calendar([{"uid": f"termin-{org_id}-{start:%Y%m%d}", "when": when, "summary": f"Termin: {org.name}", "location": where}])
    return PlainTextResponse(
        text, media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="termin-{org_id}.ics"'}
    )


@router.post("/orgs/{org_id}/block")
def block_org(org_id: int, session: Session = Depends(get_session)) -> dict:
    block(session, find_org(session, org_id))
    session.commit()
    return {"blocked": True}


@router.delete("/blocked/{blocked_id}")
def unblock(blocked_id: int, session: Session = Depends(get_session)) -> dict:
    row = session.get(Blocked, blocked_id)
    if row is None:
        raise HTTPException(404)
    for other in session.exec(select(Blocked).where(Blocked.name == row.name)):  # domain and name of the same organisation
        session.delete(other)
    session.commit()
    return {"deleted": blocked_id}


class AddressIn(BaseModel):
    address: str = Field(min_length=8, max_length=200)


@router.put("/orgs/{org_id}/address")
def set_address(org_id: int, data: AddressIn, session: Session = Depends(get_session)) -> dict:
    find_org(session, org_id)
    row = session.exec(select(Contact).where(Contact.organisation_id == org_id, Contact.kind == "address")).first()
    row = row or Contact(organisation_id=org_id, kind="address", value="")
    row.value, row.source_url = " ".join(data.address.split()), "selbst eingetragen"
    session.add(row)
    session.commit()
    return {"address": row.value}


def letter_for(request: Request, session: Session, org_id: int):
    org = find_org(session, org_id)
    camp = session.get(Campaign, org.campaign_id)
    msg = session.exec(select(Message).where(Message.organisation_id == org_id)).first()
    place = session.exec(select(Contact).where(Contact.organisation_id == org_id, Contact.kind == "address")).first()
    if msg is None or not msg.body:
        raise HTTPException(404, "Für diesen Treffer gibt es noch keinen Text.")
    source = org.source if place is None or place.source_url == org.source_url else "website"
    if place and place.source_url.startswith("https://www.openstreetmap.org/"):
        source = "openstreetmap"
    we = get(camp.concept, camp.mode).who in ("company", "group")
    people = list(session.exec(select(Contact).where(Contact.organisation_id == org_id, Contact.kind == "person")))
    me, to = sender(request, session, camp), with_titles(person_of(people))
    return build(me, org.name, place.value if place else "", msg.subject, msg.body, camp.mode, source, we, person=to)


@router.get("/orgs/{org_id}/letter.docx")
def letter_docx(org_id: int, request: Request, session: Session = Depends(get_session)) -> Response:
    data = to_docx(letter_for(request, session, org_id))
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="brief-{org_id}.docx"'})


class WatchIn(BaseModel):
    on: bool


@router.put("/campaigns/{campaign_id}/watch")
def watch_campaign(campaign_id: int, data: WatchIn, session: Session = Depends(get_session)) -> dict:
    """Look for new matches once a day while the app is running."""
    camp = session.get(Campaign, campaign_id)
    if camp is None or camp.mode == "audience":
        raise HTTPException(404)
    camp.watch, camp.seen = data.on, watch.now().isoformat()
    session.add(camp)
    session.commit()
    return {"watch": camp.watch}


class RewriteIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    style: Literal["shorter", "friendlier", "formal"]
    address: Literal["Sie", "du"] = "Sie"


@router.post("/rewrite")
def rewrite_text(data: RewriteIn, request: Request) -> dict:
    """Shorter, friendlier or more formal. Nothing is stored: the user sees the new text and can go back."""
    try:
        return {"text": rewrite(data.text, data.style, data.address, request.app.state.services.llm)}
    except LLMError as e:
        raise HTTPException(422, str(e)) from e


@router.put("/me")
def put_me(data: Me, session: Session = Depends(get_session)) -> Me:
    save_me(session, data)
    return data


@router.get("/campaigns/{campaign_id}/matches.csv", response_class=PlainTextResponse)
def matches_csv(campaign_id: int, session: Session = Depends(get_session)) -> PlainTextResponse:
    view = campaign_view(session, campaign_id)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Name", "Ort", "Titel", "Passung", "Kriterien", "Telefon", "E-Mail", "Adresse", "Website", "Stand", "Erinnerung", "Quelle"])
    for o in view["organisations"]:
        first = {c["kind"]: c["value"] for c in reversed(o["contacts"])}
        criteria = "; ".join(
            f"{c['text']}: {'ja' if c['verdict'] in ('yes', 'likely') else 'nein' if c['verdict'] == 'no' else 'unklar'}"
            for c in (o["fit"] or {}).get("criteria", [])
        )
        row = [o["name"], o["city"], o["title"], f"{o['score']:.0%}", criteria, first.get("phone"), first.get("email"), first.get("address")]
        w.writerow([safe_cell(x) for x in [*row, o["website"], STATE_NAMES[o["track"]], o["due"], o["source_url"]]])
    return PlainTextResponse(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="treffer-{campaign_id}.csv"'},
    )


@router.get("/crm.csv", response_class=PlainTextResponse)
def crm_csv(session: Session = Depends(get_session)) -> PlainTextResponse:
    """Everybody the user has dealt with, over all searches, for a customer database."""
    name = f'attachment; filename="kontakte-{date.today():%Y-%m-%d}.csv"'
    return PlainTextResponse(to_crm(session), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": name})


class LinkedInIn(BaseModel):
    per_day: int = Field(2, ge=1, le=10)


@router.post("/campaigns/{campaign_id}/linkedin")
def plan_linkedin(campaign_id: int, data: LinkedInIn, session: Session = Depends(get_session)) -> dict:
    """Spreads the best open matches over the next working days. Every day "Today" shows who is next and what to write."""
    view = campaign_view(session, campaign_id)
    todo = [o["id"] for o in view["organisations"] if o["track"] == "open" and not o["due"] and not (o["fit"] or {}).get("rejected")]
    if not todo:
        raise HTTPException(409, "Alle offenen Treffer sind schon eingeplant.")
    return {"planned": begin(session, todo, data.per_day)}


@router.get("/backup")
def backup(request: Request) -> FileResponse:
    """A complete copy of the database, also while searches are running."""
    file = request.app.state.engine.url.database
    if request.app.state.engine.dialect.name != "sqlite" or not file or file == ":memory:":
        raise HTTPException(404, "Eine Sicherung gibt es nur für eine SQLite-Datei.")
    target = Path(tempfile.mkdtemp()) / "reachpilot.db"
    with sqlite3.connect(file) as old, sqlite3.connect(target) as new:
        old.backup(new)
    new.close()
    old.close()

    def tidy() -> None:
        target.unlink(missing_ok=True)
        target.parent.rmdir()

    return FileResponse(target, filename=f"reachpilot-{date.today():%Y-%m-%d}.db", background=BackgroundTask(tidy))


@router.get("/status")
def status(request: Request) -> dict:
    """Is the language model there? Without it, searches still work, but nothing is judged or written."""
    s = request.app.state.settings
    if s.demo or s.llm == "fake":
        return {"ok": True, "model": "Demo", "help": "", "models": []}
    if s.llm != "ollama":
        name, key = (s.anthropic_model, s.anthropic_api_key) if s.llm == "anthropic" else (s.openai_model, s.openai_api_key)
        return {"ok": bool(key), "model": name, "help": "" if key else "Der API-Schlüssel fehlt in der Datei .env.", "models": []}
    start = time.monotonic()
    try:
        r = httpx.get(f"{s.ollama_url.rstrip('/')}/api/tags", timeout=3)
        r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return {"ok": False, "model": s.ollama_model, "help": "Ollama läuft nicht. Starte es mit: ollama serve", "models": []}
    there = any(m == s.ollama_model or m.split(":")[0] == s.ollama_model for m in models)
    help_text = "" if there else f"Das Modell fehlt noch. Lade es mit: ollama pull {s.ollama_model}"
    return {"ok": there, "model": s.ollama_model, "help": help_text, "models": models, "ms": round((time.monotonic() - start) * 1000)}
