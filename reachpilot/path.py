"""From a stranger to a conversation on LinkedIn or Xing, one step at a time.

Every step says what is allowed, and its text is ready to copy. ReachPilot never opens LinkedIn, reads no profile and sends nothing: their rules
forbid it, and so does § 7 UWG for advertising without consent. An offer comes last, and only after a documented yes."""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import quote

from sqlmodel import Session, select

from reachpilot.concepts import Concept, get
from reachpilot.desk import PLANNED, note, set_due, set_state, track_of, workday
from reachpilot.firm import Firm
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Entry, Message, Organisation
from reachpilot.occasions import greeting
from reachpilot.people import hello, with_titles
from reachpilot.writer import for_recipient

INVITE = 200  # characters a personal invitation may have with a free account
KEYS = ("find", "notice", "connect", "thanks", "ask", "offer")
DONE = {  # what the history says once a step is done
    "find": "LinkedIn: Person gefunden",
    "notice": "LinkedIn: auf einen Beitrag geantwortet",
    "connect": "LinkedIn: Kontaktanfrage geschickt",
    "thanks": "LinkedIn: bedankt und gefragt",
    "ask": "LinkedIn: um Erlaubnis gebeten",
    "offer": "LinkedIn: Angebot geschickt",
}
WAIT = {"find": 0, "notice": 3, "connect": 5, "thanks": 4, "ask": 4, "offer": 7}  # days until the next step makes sense
LIGHT = {"find": "go", "notice": "go", "connect": "care", "thanks": "care", "ask": "care", "offer": "stop"}


@dataclass
class Step:
    key: str
    state: str  # done | now | later
    light: str  # go | care | stop
    text: str = ""
    limit: int = 0


def person_of(contacts: list) -> str:
    """The name of whoever is written to: 'Max Muster, Geschäftsführung' gives 'Max Muster'. Entered by hand beats the imprint."""
    people = [c for c in contacts if (c["kind"] if isinstance(c, dict) else c.kind) == "person"]
    people.sort(key=lambda c: (c["source_url"] if isinstance(c, dict) else c.source_url) != "selbst eingetragen")
    if not people:
        return ""
    value = people[0]["value"] if isinstance(people[0], dict) else people[0].value
    return value.split(",")[0].strip()


def search_words(name: str, person: str, roles: list[str]) -> str:
    """To type into the search field of LinkedIn. The imprint names who runs the company: no help for somebody who looks for its buyer."""
    leads = not roles or bool(re.match(r"Geschäftsführ|Inhab|Vorstand|Leitung$", roles[0]))
    firm = " ".join(re.sub(r"\s+(?:g?GmbH|UG|AG|KG|SE|OHG|eG|e\.V\.|mbH)\b.*$", "", re.split(r"\s[-–]\s", name)[0]).split()[:4])
    return f"{with_titles(person).removeprefix('Dr. ')} {firm}" if person and leads else f"{(roles or ['Geschäftsführung'])[0]} {firm}"


def linkedin_link(name: str, person: str, roles: list[str]) -> str:
    """Opens the search for people on LinkedIn with these words. The user clicks it, the app never does."""
    return f"https://www.linkedin.com/search/results/people/?keywords={quote(search_words(name, person, roles), safe='')}"


def _who(me: Me, concept: Concept) -> str:
    """Says openly whom the sender works for: hiding a business purpose is not allowed either (§ 5a UWG)."""
    at = f"Ich arbeite bei {me.short}" if isinstance(me, Firm) and me.firm else f"Ich bin {me.name}" if me.name else ""
    about = f"beschäftige mich mit {concept.field}" if concept.field else ""
    if at and about:
        return f"{at} und {about}."
    return f"{at}." if at else f"Ich {about}." if about else ""


def invitation(name: str, person: str, occasion: dict | None, me: Me, concept: Concept) -> str:
    """A contact request without a word of advertising. Too long? Then the least important part goes first."""
    reason = greeting(occasion) if occasion else f"ich bin auf {name} aufmerksam geworden."
    start, who, end = hello(person), _who(me, concept), "Auf gute Vernetzung!"
    at = who.split(" und beschäftige")[0].rstrip(".") + "." if who else ""
    for parts in ([start, reason, who, end], [start, reason, who], [start, reason, at], [start, reason], [start, who], [start, end]):
        text = " ".join(p for p in parts if p)
        if len(text) <= INVITE:
            return text
    return text[:INVITE]


def _question(occasion: dict | None, concept: Concept) -> str:
    if occasion and occasion["kind"] == "research":
        name = occasion.get("acronym") or "diesem Projekt"
        return f"Wie geht es nach {name} weiter: Planen Sie schon das nächste Entwicklungsvorhaben?"
    if occasion and occasion["kind"] == "award":
        return "Wie stemmen Sie so einen Auftrag: allein mit dem eigenen Team, oder holen Sie sich Unterstützung dazu?"
    return f"Welche Erfahrung haben Sie bisher mit {concept.field}?" if concept.field else "Was beschäftigt Ihren Betrieb gerade am meisten?"


def texts(name: str, person: str, occasion: dict | None, me: Me, concept: Concept, pitch: str, body: str) -> dict[str, str]:
    """pitch: the offer in a sentence. body: the letter, whose middle becomes the offer once it is allowed."""
    bye = f"Viele Grüße\n{me.name}".strip()
    greet = hello(person)
    core = re.sub(r"\A\s*Guten Tag[^\n]*,\s*", "", body.strip())
    core = re.sub(r"\n+\s*Mit freundlichen Grüßen.*\Z", "", core, flags=re.S).strip()
    return {
        "find": search_words(name, person, concept.roles),
        "notice": "",
        "connect": invitation(name, person, occasion, me, concept),
        "thanks": f"{greet}\n\ndanke fürs Vernetzen. Eine Frage aus Interesse: {_question(occasion, concept)}\n\n{bye}",
        "ask": f"{greet}\n\nvielen Dank für Ihre Antwort. {pitch} Darf ich Ihnen dazu eine kurze Zusammenfassung schicken? "
        f"Ein kurzes Nein ist völlig in Ordnung.\n\n{bye}",
        "offer": f"{greet}\n\nvielen Dank, dass ich Ihnen etwas dazu schicken darf.\n\n{core[:1].upper() + core[1:]}\n\n{bye}" if core else "",
    }


def _said(session: Session, org_id: int, kind: str) -> list[Entry]:
    return list(session.exec(select(Entry).where(Entry.organisation_id == org_id, Entry.kind == kind).order_by(Entry.id)))


def consent_of(session: Session, org_id: int) -> str:
    found = _said(session, org_id, "consent")
    return found[-1].text if found else ""


def done_steps(session: Session, org_id: int) -> set[str]:
    by_text = {v: k for k, v in DONE.items()}
    return {by_text[e.text] for e in _said(session, org_id, "step") if e.text in by_text}


def steps(session: Session, org: Organisation, said: dict[str, str]) -> list[Step]:
    """said: the texts, see texts(). The first step after the last one done is the one that counts now."""
    done, allowed = done_steps(session, org.id), bool(consent_of(session, org.id))
    last = max((KEYS.index(k) for k in done), default=-1)
    out = []
    for i, key in enumerate(KEYS):
        state = "done" if i <= last else "now" if i == last + 1 else "later"
        light = "go" if key == "offer" and allowed else LIGHT[key]
        out.append(Step(key, state, light, said.get(key, ""), INVITE if key == "connect" else 0))
    return out


def plan(session: Session, org: Organisation, camp: Campaign, me: Me) -> list[Step]:
    """The whole way for one match, with every text ready to copy."""
    concept = get(camp.concept, camp.mode)
    contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id).order_by(Contact.id)))
    msg = session.exec(select(Message).where(Message.organisation_id == org.id)).first()
    offer = json.loads(camp.profile_json or "{}").get("offer_summary", "")
    sentence = re.split(r"(?<=[.!?])\s+", for_recipient(offer, "sales"))[0].strip()
    pitch = sentence if not sentence or sentence[-1] in ".!?" else f"{sentence}."
    occasion = json.loads(org.raw_json).get("occasion")
    return steps(session, org, texts(org.name, person_of(contacts), occasion, me, concept, pitch, msg.body if msg else ""))


def next_step(session: Session, org_id: int) -> str:
    """The step the user is at, once they have begun. Empty if they never did or everything is done."""
    done = done_steps(session, org_id)
    if not done:
        return KEYS[0] if any(e.text == PLANNED for e in _said(session, org_id, "step")) else ""
    last = max(KEYS.index(k) for k in done)
    return KEYS[last + 1] if last < len(KEYS) - 1 else ""


def begin(session: Session, org_ids: list[int], per_day: int, today: date | None = None) -> int:
    """A few people a day, on working days: more would look like a machine, and free accounts allow only a few personal requests."""
    day = today or date.today()
    for i, org_id in enumerate(org_ids):
        if i and i % per_day == 0:
            day += timedelta(days=1)
        day = workday(day)
        note(session, org_id, "step", PLANNED)
        set_due(session, org_id, day.isoformat())
    session.commit()
    return len(org_ids)


def finish(session: Session, org: Organisation, key: str, today: date | None = None) -> None:
    """Marks a step as done and sets the reminder for the next one."""
    today = today or date.today()
    note(session, org.id, "step", DONE[key])
    if key == "connect" and track_of(session, org.id).state == "open":
        set_state(session, org, "contacted")
    day = today + timedelta(days=WAIT[key])
    day = workday(day) if WAIT[key] else day
    set_due(session, org.id, day.isoformat())


def allow(session: Session, org: Organisation, words: str, way: str, today: date | None = None) -> str:
    """Files a consent the way it has to be proven later: when, where, and what was said."""
    today = today or date.today()
    text = f"Einwilligung am {today.day}.{today.month}.{today.year} über {way}: „{' '.join(words.split())[:600]}“"
    note(session, org.id, "consent", text)
    if way == "E-Mail":
        for c in session.exec(select(Contact).where(Contact.organisation_id == org.id, Contact.kind == "email")):
            c.legal_basis = "consent"
            session.add(c)
    if track_of(session, org.id).state in ("open", "contacted"):
        set_state(session, org, "answered")
    return text


def set_person(session: Session, org: Organisation, name: str, role: str) -> str:
    """The contact person chosen by the user goes before everybody from the imprint."""
    value = ", ".join(x for x in (" ".join(name.split())[:80], " ".join(role.split())[:80]) if x)
    row = session.exec(
        select(Contact).where(Contact.organisation_id == org.id, Contact.kind == "person", Contact.source_url == "selbst eingetragen")
    ).first() or Contact(organisation_id=org.id, kind="person", value="", source_url="selbst eingetragen")
    row.value = value
    session.add(row)
    return value
