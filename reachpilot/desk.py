"""Keeping track: where the user stands with each organisation, what is due today and how to ask again.

Everything here is rules and hand-written text. A reminder that comes too late or a wrong date helps nobody."""

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlmodel import Session, func, select

from reachpilot.concepts import get
from reachpilot.hours import holidays
from reachpilot.models import Blocked, Campaign, Contact, Entry, Message, Organisation, Post, Track

WAIT = {"job_application": 10, "sales": 7, "inquiry": 5}  # days until it is polite to ask again
STATE_NAMES = {"open": "offen", "contacted": "kontaktiert", "answered": "Antwort da", "won": "Zusage", "lost": "Absage"}
DID = ("sent", "call", "step", "reply", "consent", "state")  # entries that mean the user has done something
PLANNED = "LinkedIn: eingeplant"
MONTHS = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()


def is_workday(day: date) -> bool:
    """No weekend and none of the holidays all of Germany has: nobody wants a business message at Christmas."""
    return day.weekday() < 5 and day not in holidays(day.year)


def workday(day: date) -> date:
    """The day itself, or the next one on which an office is open."""
    while not is_workday(day):
        day += timedelta(days=1)
    return day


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
        row.due = workday(today + timedelta(days=days)).isoformat() if days else ""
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

    done: int = 0  # organisations the user dealt with today

    def week(self, today: date) -> list[dict]:
        """The next seven days, each with what waits there."""
        out = []
        for i in range(1, 8):
            day = today + timedelta(days=i)
            people = [x for x in self.soon if x.track.due == day.isoformat()]
            posts = [(p, c) for p, c in self.later_posts if p.day == day.isoformat()]
            out.append({"day": day, "people": people, "posts": posts, "many": len(people) + len(posts), "free": not is_workday(day)})
        return out

    @property
    def open(self) -> int:
        return len(self.due) + len(self.posts) + len(self.fresh)


def desk(session: Session, today: date | None = None) -> Desk:
    """Everything that waits for the user, over all searches."""
    today = today or date.today()
    out = Desk(counts=dict.fromkeys(STATE_NAMES, 0))
    # every page shows the number of open things: what waits for nobody is only counted, not loaded
    known = select(Track.state, func.count()).join(Organisation, Organisation.id == Track.organisation_id)
    out.counts |= dict(session.exec(known.join(Campaign, Campaign.id == Organisation.campaign_id).group_by(Track.state)).all())
    rows = session.exec(
        select(Track, Organisation, Campaign)
        .join(Organisation, Organisation.id == Track.organisation_id)
        .join(Campaign, Campaign.id == Organisation.campaign_id)
        .where(Track.due != "")
        .order_by(Track.due, Track.id)
    ).all()
    ids = [o.id for _, o, _ in rows]
    contacts: dict[int, dict[str, str]] = {}
    for c in session.exec(select(Contact).where(Contact.organisation_id.in_(ids)).order_by(Contact.id)):
        contacts.setdefault(c.organisation_id, {}).setdefault(c.kind, c.value)
    for t, org, camp in rows:
        if t.state not in ("won", "lost"):
            days = (today - date.fromisoformat(t.due)).days
            item = Due(org, camp, t, days, contacts.get(org.id, {}))
            if days >= 0:
                out.due.append(item)
            elif days >= -7:
                out.soon.append(item)
    midnight = datetime.combine(today, datetime.min.time()).astimezone(UTC)
    did = select(Entry.organisation_id).where(Entry.kind.in_(DID), Entry.created_at >= midnight, Entry.text != PLANNED)
    out.done = len(set(session.exec(did)))
    planned = select(Post, Campaign).join(Campaign, Campaign.id == Post.campaign_id).where(Post.status == "draft").order_by(Post.day, Post.id)
    for post, camp in session.exec(planned).all():
        days = (today - date.fromisoformat(post.day)).days
        if 0 <= days <= 14:  # older plans were given up
            out.posts.append((post, camp))
        elif -7 <= days < 0:
            out.later_posts.append((post, camp))
    latest = session.exec(select(Campaign).order_by(Campaign.id.desc()).limit(30)).all()
    drafts = dict(
        session.exec(
            select(Organisation.campaign_id, func.count(Message.id))
            .join(Message, Organisation.id == Message.organisation_id)
            .join(Track, Track.organisation_id == Organisation.id, isouter=True)
            .where(Organisation.campaign_id.in_([c.id for c in latest]), Message.status.in_(("draft", "approved")))
            .where((Track.state == "open") | (Track.id.is_(None)))
            .group_by(Organisation.campaign_id)
        ).all()
    )
    for camp in latest:
        if camp.status == "intake":
            out.waiting.append((camp, "intake", 0))
        elif camp.status == "ready" and camp.mode != "audience" and camp.id in drafts:
            out.waiting.append((camp, "drafts", drafts[camp.id]))
    out.waiting = out.waiting[:6]
    from reachpilot.watch import fresh

    out.fresh = fresh(session)
    return out
