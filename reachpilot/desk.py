"""Keeping track: where the user stands with each organisation, what is due today and how to ask again.

Everything here is rules and hand-written text. A reminder that comes too late or a wrong date helps nobody."""

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlmodel import Session, select

from reachpilot.concepts import get
from reachpilot.models import Blocked, Campaign, Contact, Entry, Message, Organisation, Post, Track

WAIT = {"job_application": 10, "sales": 7, "inquiry": 5}  # days until it is polite to ask again
STATE_NAMES = {"open": "offen", "contacted": "kontaktiert", "answered": "Antwort da", "won": "Zusage", "lost": "Absage"}
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()


def easter(year: int) -> date:
    """Gauss, for the holidays that move with it."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, day = divmod(h + k - 7 * m + 114, 31)
    return date(year, month, day + 1)


def is_workday(day: date) -> bool:
    """No weekend and none of the holidays all of Germany has: nobody wants a business message at Christmas."""
    moving = {easter(day.year) + timedelta(days=n) for n in (-2, 1, 39, 50)}
    return day.weekday() < 5 and (day.month, day.day) not in {(1, 1), (5, 1), (10, 3), (12, 25), (12, 26)} and day not in moving


def track_of(session: Session, org_id: int) -> Track:
    return session.exec(select(Track).where(Track.organisation_id == org_id)).first() or Track(organisation_id=org_id)


def note(session: Session, org_id: int, kind: str, text: str) -> Entry:
    entry = Entry(organisation_id=org_id, kind=kind, text=text.strip()[:8000])
    session.add(entry)
    return entry


def set_state(session: Session, org: Organisation, state: str, today: date | None = None) -> Track:
    """A new state also moves the reminder: ask again after a contact, react soon to an answer, be done after yes or no."""
    today = today or date.today()
    row = track_of(session, org.id)
    if row.state != state:
        note(session, org.id, "state", STATE_NAMES[state])
        mode = session.get(Campaign, org.campaign_id).mode
        days = {"contacted": WAIT.get(mode, 7), "answered": 1}.get(state)
        row.due = (today + timedelta(days=days)).isoformat() if days else ""
    row.state, row.updated_at = state, datetime.now(UTC)
    session.add(row)
    return row


def set_due(session: Session, org_id: int, due: str) -> Track:
    row = track_of(session, org_id)
    row.due, row.updated_at = due, datetime.now(UTC)
    session.add(row)
    return row


def history(session: Session, org_id: int) -> list[Entry]:
    return list(session.exec(select(Entry).where(Entry.organisation_id == org_id).order_by(Entry.created_at.desc(), Entry.id.desc())))


def block(session: Session, org: Organisation) -> None:
    """The organisation objected: nothing more goes out, and no later search shows it again."""
    for key in {org.dedupe_key, org.name_key} - {""}:
        if not session.exec(select(Blocked).where(Blocked.key == key)).first():
            session.add(Blocked(key=key, name=org.name))
    for msg in session.exec(select(Message).where(Message.organisation_id == org.id)):
        if msg.status != "sent":
            msg.status, msg.block_reason = "blocked", "Möchte nicht mehr kontaktiert werden."
            session.add(msg)
    set_state(session, org, "lost")
    note(session, org.id, "note", "Möchte nicht mehr kontaktiert werden. Gesperrt für alle Suchen.")


def blocked_keys(session: Session) -> set[str]:
    return set(session.exec(select(Blocked.key)))


def in_words(day: date) -> str:
    return f"{day.day}. {MONTHS[day.month - 1]}"


def _first_contact(session: Session, org_id: int) -> date | None:
    said = (Entry.kind == "sent") | ((Entry.kind == "state") & (Entry.text == STATE_NAMES["contacted"]))
    first = session.exec(select(Entry).where(Entry.organisation_id == org_id, said).order_by(Entry.created_at)).first()
    return first.created_at.date() if first else None


def _news_since(session: Session, org: Organisation, since: date | None) -> str:
    """'Glückwunsch zum Auftrag „Neubau Kita“.' if that happened after the first message."""
    entry = session.exec(select(Entry).where(Entry.organisation_id == org.id, Entry.kind == "occasion").order_by(Entry.id.desc())).first()
    if not entry or not since or entry.created_at.date() < since:
        return ""
    from reachpilot.occasions import greeting

    return greeting(json.loads(org.raw_json)["occasion"])


def follow_up(session: Session, org: Organisation, signature: str) -> str:
    """A short, friendly question about a message that got no answer."""
    camp = session.get(Campaign, org.campaign_id)
    concept = get(camp.concept, camp.mode)
    we = concept.who in ("company", "group")
    since = _first_contact(session, org.id)
    when = f"am {in_words(since)}" if since else "vor einigen Tagen"
    bye = f"Mit freundlichen Grüßen\n{signature}".strip()
    if camp.mode == "job_application":
        job = f" auf die Stelle „{org.title}“" if org.title and not concept.from_map else ""
        text = (
            f"Guten Tag,\n\n{when} habe ich mich bei Ihnen{job} beworben. Ich interessiere mich weiterhin sehr dafür. "
            "Können Sie mir sagen, wie es im Verfahren weitergeht? Wenn Ihnen noch etwas fehlt, schicke ich es gern nach."
        )
    elif camp.mode == "sales":
        news = _news_since(session, org, since)
        text = (
            f"Guten Tag,\n\n{f'{news} {when.capitalize()}' if news else when} {'haben wir' if we else 'habe ich'} Ihnen geschrieben. "
            f"{'Haben Sie unser Angebot gesehen' if we else 'Haben Sie mein Angebot gesehen'}, und ist das Thema bei Ihnen gerade wichtig? "
            f"Falls nicht, genügt ein kurzes Nein, dann {'melden wir uns' if we else 'melde ich mich'} nicht mehr."
        )
    else:
        subject = org.name if not concept.title[0] else concept.title[0]
        text = (
            f"Guten Tag,\n\n{when} {'haben wir' if we else 'habe ich'} Ihnen eine Anfrage geschickt ({subject}). "
            f"Ist sie bei Ihnen angekommen, und können Sie {'uns' if we else 'mir'} dazu schon etwas sagen? "
            f"Wenn es nicht passt, hilft {'uns' if we else 'mir'} auch eine kurze Absage."
        )
    return f"{text}\n\n{bye}"


@dataclass
class Due:
    org: Organisation
    campaign: Campaign
    track: Track
    days: int  # overdue days, negative for the future
    contacts: dict[str, str] = field(default_factory=dict)


@dataclass
class Desk:
    due: list[Due] = field(default_factory=list)
    soon: list[Due] = field(default_factory=list)
    posts: list[tuple[Post, Campaign]] = field(default_factory=list)
    later_posts: list[tuple[Post, Campaign]] = field(default_factory=list)
    waiting: list[tuple[Campaign, str, int]] = field(default_factory=list)  # campaign, what for, how many
    counts: dict[str, int] = field(default_factory=dict)
    fresh: list[tuple[Campaign, int]] = field(default_factory=list)  # standing searches with new matches

    @property
    def open(self) -> int:
        return len(self.due) + len(self.posts) + len(self.fresh)


def desk(session: Session, today: date | None = None) -> Desk:
    """Everything that waits for the user, over all searches."""
    today = today or date.today()
    out = Desk(counts=dict.fromkeys(STATE_NAMES, 0))
    rows = session.exec(
        select(Track, Organisation, Campaign)
        .join(Organisation, Organisation.id == Track.organisation_id)
        .join(Campaign, Campaign.id == Organisation.campaign_id)
        .order_by(Track.due, Track.id)
    ).all()
    ids = [o.id for t, o, _ in rows if t.due]
    contacts: dict[int, dict[str, str]] = {}
    for c in session.exec(select(Contact).where(Contact.organisation_id.in_(ids)).order_by(Contact.id)):
        contacts.setdefault(c.organisation_id, {}).setdefault(c.kind, c.value)
    for t, org, camp in rows:
        out.counts[t.state] = out.counts.get(t.state, 0) + 1
        if t.due and t.state not in ("won", "lost"):
            days = (today - date.fromisoformat(t.due)).days
            item = Due(org, camp, t, days, contacts.get(org.id, {}))
            if days >= 0:
                out.due.append(item)
            elif days >= -7:
                out.soon.append(item)
    planned = select(Post, Campaign).join(Campaign, Campaign.id == Post.campaign_id).where(Post.status == "draft").order_by(Post.day, Post.id)
    for post, camp in session.exec(planned).all():
        days = (today - date.fromisoformat(post.day)).days
        if 0 <= days <= 14:  # older plans were given up
            out.posts.append((post, camp))
        elif -7 <= days < 0:
            out.later_posts.append((post, camp))
    for camp in session.exec(select(Campaign).order_by(Campaign.id.desc()).limit(30)):
        if camp.status == "intake":
            out.waiting.append((camp, "intake", 0))
        elif camp.status == "ready" and camp.mode != "audience":
            drafts = session.exec(
                select(Message.id)
                .join(Organisation, Organisation.id == Message.organisation_id)
                .join(Track, Track.organisation_id == Organisation.id, isouter=True)
                .where(Organisation.campaign_id == camp.id, Message.status.in_(("draft", "approved")), (Track.state == "open") | (Track.id.is_(None)))
            ).all()
            if drafts:
                out.waiting.append((camp, "drafts", len(drafts)))
    out.waiting = out.waiting[:6]
    from reachpilot.watch import fresh

    out.fresh = fresh(session)
    return out
