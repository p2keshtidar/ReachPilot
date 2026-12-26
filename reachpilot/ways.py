"""Other ways to reach somebody than the usual letter: dropping in, a postcard, an introduction, a trial. The ideas and their texts stand in
ways.txt. Here is only decided which of them fit a match, and what is known already is filled in. What is not known stays in square brackets
for the user, nothing is made up."""

import json
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from reachpilot.concepts import Concept, get
from reachpilot.desk import note, set_due, set_state, track_of, workday
from reachpilot.hours import read
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Entry, Organisation
from reachpilot.occasions import greeting
from reachpilot.people import hello
from reachpilot.send.policy import is_legal_person
from reachpilot.writer import for_recipient

GROUP = {  # base plan of a concept -> group in ways.txt
    "customers": "sell", "clients": "sell", "resellers": "resell", "partners": "partner", "local": "partner", "places": "partner",
    "sponsors": "sponsor", "press": "press", "investors": "invest", "job": "job", "initiative": "job", "offers": "ask", "advisor": "ask",
    "suppliers": "ask", "tenders": "", "appointment": "book", "venue": "book", "housing": "home", "offer": "offer", "event": "event",
    "hire": "hire", "members": "members", "topic": "topic", "selling": "topic", "visible": "visible", "donate": "donate", "survey": "survey",
    "wanted": "wanted", "dating": "",
}  # fmt: skip
GROUPS: dict[str, tuple[str, str]] = {  # in the order of the overview
    "sell": ("Firmen als Kunden", "Companies as customers"),
    "resell": ("Läden, die dein Produkt verkaufen", "Shops that sell your product"),
    "partner": ("Partner", "Partners"),
    "sponsor": ("Sponsoren", "Sponsors"),
    "invest": ("Geldgeber", "Investors"),
    "press": ("Presse", "Press"),
    "job": ("Arbeitgeber", "Employers"),
    "ask": ("Handwerker und Dienstleister", "Tradespeople and services"),
    "book": ("Praxen und Orte", "Practices and venues"),
    "home": ("Vermieter", "Landlords"),
    "offer": ("Viele Kunden", "Many customers"),
    "event": ("Gäste", "Guests"),
    "hire": ("Bewerber", "Applicants"),
    "members": ("Mitglieder und Helfer", "Members and helpers"),
    "donate": ("Spender", "Donors"),
    "survey": ("Teilnehmer", "Participants"),
    "topic": ("Leser und Fachleute", "Readers and experts"),
    "visible": ("Personaler", "Recruiters"),
    "wanted": ("Leute in deiner Nähe", "People near you"),
}
DONE = "Weg gegangen: "
_PUBLIC = re.compile(
    r"(?i)\b(?:stadt|gemeinde|landkreis|amt|\w*behörde|ministerium|universität|hochschule|\w*schule|gymnasium|kita|klinik\w*|krankenhaus)\b"
)
_SLOT = re.compile(r"\{(\w+)\}")


class Way(BaseModel):
    id: str
    title: tuple[str, str]
    groups: list[str]
    needs: list[str] = Field(default_factory=list)
    never: list[str] = Field(default_factory=list)
    light: str = "go"  # go | care
    minutes: int = 10
    wait: int = 7  # days until asking again
    contact: bool = True  # whether the other side has heard from the user afterwards
    why: tuple[str, str] = ("", "")
    law: tuple[str, str] = ("", "")
    text: str = ""


def _pair(value: str) -> tuple[str, str]:
    german, _, english = value.partition(" | ")
    return german.strip(), english.strip()


def load_ways(text: str) -> list[Way]:
    out = []
    for block in re.split(r"(?m)^(?==\s)", text)[1:]:
        head, _, body = block.partition("\ntext\n")
        first, *lines = [x for x in head.splitlines() if x.strip() and not x.startswith("#")]
        name, title = first.lstrip("= ").split(" | ", 1)
        try:
            a = dict(x.split("=", 1) for x in lines)
            lists = {k: [x.strip() for x in a.get(k, "").split(",") if x.strip()] for k in ("for", "needs", "not")}
            if unknown := set(lists["for"]) - set(GROUPS):
                raise ValueError(f"unknown group {unknown}")
            body = "\n".join(x for x in body.splitlines() if not x.startswith("#")).strip()
            way = Way(id=name.strip(), title=_pair(title), groups=lists["for"], needs=lists["needs"], never=lists["not"], text=body)
            way.light, way.minutes, way.wait = a.get("light", "go"), int(a.get("time", 10)), int(a.get("wait", 7))
            way.contact, way.why, way.law = a.get("contact") != "no", _pair(a["why"]), _pair(a.get("law", ""))
        except (KeyError, ValueError) as e:
            raise ValueError(f"ways.txt, {name.strip()!r}: {e}") from e
        out.append(way)
    return out


@lru_cache(maxsize=1)
def ways() -> tuple[Way, ...]:
    return tuple(load_ways((Path(__file__).parent / "ways.txt").read_text(encoding="utf-8")))


def group_of(concept: Concept) -> str:
    return GROUP.get(concept.plan, "")


def group_for_match(concept: Concept) -> str:
    """A match of a people goal is a place or a group where these people are, so it is asked like a partner."""
    if concept.door == "people":
        return {"selling": "sell", "donate": "sponsor", "visible": "job", "dating": ""}.get(concept.plan, "partner")
    return group_of(concept)


def filled(text: str, known: dict[str, str]) -> str:
    """Every line whose word is not known is left out. After the greeting a sentence goes on in lower case, as German letters do."""
    out: list[str] = []
    for line in text.splitlines():
        if any(not known.get(slot, "") for slot in _SLOT.findall(line)):
            continue
        line = _SLOT.sub(lambda m: known[m[1]], line)
        after = bool(out) and out[-1].startswith("Guten Tag") and out[-1].endswith(",")
        if after:
            line = re.sub(r"^(?:Ich|Wir|Mein|Meine|Unser|Unsere|Unseren|In|Bei)\b", lambda m: m[0].lower(), line)
        elif out and re.search(r"[.!?]$", out[-1]):
            line = re.sub(r"^ich\b", "Ich", line)
        out += ["", line] if known.get("gruss") and line == known["gruss"] else [line]
    return re.sub(r"(?m)^(Guten Tag[^\n]*,)\n(?=\S)", r"\1\n\n", "\n".join(out))


def _facts(session: Session, org: Organisation) -> tuple[set[str], str, dict | None]:
    """What the app knows about a match, the name of a person, and the occasion."""
    raw = json.loads(org.raw_json or "{}")
    contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id).order_by(Contact.id)))
    people = sorted((c for c in contacts if c.kind == "person"), key=lambda c: c.source_url != "selbst eingetragen")
    known = {c.kind for c in contacts} | ({"occasion"} if raw.get("occasion") else set()) | ({"website"} if org.website else set())
    if read(raw.get("opening_hours") or ""):
        known.add("hours")
    if is_legal_person(org.name):
        known.add("legal")
    return known, people[0].value.split(",")[0].strip() if people else "", raw.get("occasion")


def done(session: Session, org_id: int) -> set[str]:
    names = {f"{DONE}{w.title[0]}": w.id for w in ways()}
    said = session.exec(select(Entry.text).where(Entry.organisation_id == org_id, Entry.kind.in_(("sent", "step"))))
    return {names[x] for x in said if x in names}


def for_match(session: Session, org: Organisation, camp: Campaign, me: Me) -> list[Way]:
    """The ways that fit this match, best first, with everything filled in that is known. Those already gone come last."""
    concept, profile = get(camp.concept, camp.mode), json.loads(camp.profile_json or "{}")
    group = group_for_match(concept)
    known, person, occasion = _facts(session, org)
    public = bool(_PUBLIC.search(org.name)) or bool({"Behörde", "Schule", "Hochschule", "Kita", "Krankenhaus"} & set(concept.industries))
    offer = for_recipient(profile.get("offer_summary", ""), camp.mode)
    offer = offer if camp.mode == "job_application" else " ".join(re.split(r"(?<=[.!?])\s+", offer)[:2])
    if offer:  # typed in a hurry: "wer repariert mein Fahrrad"
        offer = offer[0].upper() + offer[1:]
        offer = f"{offer[:-1]}?" if re.match(r"(?:Wer|Was|Wo|Wie|Wann|Welche\w*)\b[^.!?]*\.$", offer) else offer
    firm = getattr(me, "short", "") if me.firm else ""
    words = {
        "name": org.name,
        "hallo": hello(person),
        "ich": f"Ich bin {me.name}{' von ' + (firm or me.firm) if me.firm else ''}." if me.name else "",
        "angebot": offer,
        "ort": org.city or next(iter(profile.get("regions") or []), ""),
        "anlass": greeting(occasion) if occasion else "",
        "gruss": f"Viele Grüße\n{me.name}" if me.name else "Viele Grüße",
    }
    gone = done(session, org.id)
    fits = [w for w in ways() if group in w.groups and set(w.needs) <= known and not (public and "public" in w.never)]
    # what uses more of what is known about this match is more personal than what would suit anybody
    fits.sort(key=lambda w: (w.id in gone, -2 * ("occasion" in w.needs) - (w.groups[0] == group) - (0.5 * len(w.needs))))
    return [w.model_copy(update={"text": filled(w.text, words)}) for w in fits]


def for_many(concept: Concept) -> list[Way]:
    """Ideas beside a posting plan. Nothing about a single recipient is known here."""
    group = group_of(concept)
    return [w for w in ways() if group in w.groups]


def take(session: Session, org: Organisation, way: Way, today: date | None = None) -> str:
    """The user has gone this way: it stands in the history, and the reminder moves."""
    today = today or date.today()
    note(session, org.id, "sent" if way.contact else "step", f"{DONE}{way.title[0]}")
    if way.contact and track_of(session, org.id).state == "open":
        set_state(session, org, "contacted", today)
    due = workday(today + timedelta(days=way.wait)).isoformat()
    set_due(session, org.id, due)
    return due
