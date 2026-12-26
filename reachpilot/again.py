"""A search from an earlier version, run once more.

Whoever got "any restaurants" for "persisches Restaurant" opens the same search again and expects the right ones. So its words are read anew, and
matches nobody has touched make way for those that fit. A thumb, a note, a changed or sent message: whatever the user did with a match keeps it."""

import logging
import re

from sqlmodel import Session, select

from reachpilot.concepts import get, usual_places
from reachpilot.embed import fold
from reachpilot.instant import instant_profile
from reachpilot.models import BlindRating, Campaign, Contact, Entry, Feedback, FitResult, Message, Organisation, Research, Score, Track
from reachpilot.profile import READING, TargetProfile

log = logging.getLogger(__name__)
ABOUT_A_MATCH = (Contact, Research, Score, FitResult, Feedback, BlindRating, Message, Track, Entry)


def is_outdated(profile: dict) -> bool:
    """Whether the search ran before the app paid attention to every word. A posting plan has a profile of its own."""
    return "offer_summary" in profile and profile.get("reading", 0) < READING


def read_again(camp: Campaign, profile: TargetProfile, sources: dict) -> TargetProfile:
    """The same description with today's eyes. What the user typed into the form by hand stays."""
    own_map = sources.get("openstreetmap")
    is_town, is_district = getattr(own_map, "is_town", lambda name: True), getattr(own_map, "is_district", None)
    try:
        fresh = instant_profile(camp.description, camp.mode, camp.concept, is_town, is_district)
    except Exception as e:
        log.warning("not read again: %s", e)
        fresh = None
    if fresh is None:
        return profile.model_copy(update={"reading": READING})
    usual = {fold(i) for i in [*get(camp.concept, camp.mode).industries, *usual_places(camp.concept), *fresh.industries]}
    by_hand = any(fold(i) not in usual for i in profile.industries)
    known = {fold(x)[:6] for x in [*fresh.must_have, *fresh.nice_to_have]}
    says_home = re.search(r"home.?office|remote|von zu hause", fold(camp.description))
    return profile.model_copy(
        update={
            "reading": READING,
            "industries": profile.industries if by_hand else fresh.industries,
            "must_have": [*fresh.must_have, *(m for m in profile.must_have if fold(m)[:6] not in known)],
            "nice_to_have": [*fresh.nice_to_have, *(n for n in profile.nice_to_have if fold(n)[:6] not in known)],
            "regions": profile.regions or fresh.regions,
            "job_titles": profile.job_titles or fresh.job_titles,
            "remote_ok": fresh.remote_ok if says_home else profile.remote_ok,
        }
    )


def _touched(session: Session, ids: list[int]) -> set[int]:
    def those(table, *where) -> set[int]:
        return set(session.exec(select(table.organisation_id).where(table.organisation_id.in_(ids), *where)))

    changed = those(Message, Message.edited) | those(Message, Message.status != "draft", Message.status != "failed", Message.status != "blocked")
    talked = those(Track, Track.state != "open") | those(Track, Track.note != "") | those(Entry, Entry.kind != "occasion")
    return those(Feedback) | those(BlindRating) | changed | talked


def make_way(session: Session, campaign_id: int) -> int:
    """Removes the matches of a search that nobody has done anything with, and says how many."""
    ids = list(session.exec(select(Organisation.id).where(Organisation.campaign_id == campaign_id)))
    own = set(session.exec(select(Organisation.id).where(Organisation.campaign_id == campaign_id, Organisation.source == "find")))
    gone = set(ids) - _touched(session, ids) - own
    for table in ABOUT_A_MATCH:
        for row in session.exec(select(table).where(table.organisation_id.in_(gone))):
            session.delete(row)
    for org in session.exec(select(Organisation).where(Organisation.id.in_(gone))):
        session.delete(org)
    session.commit()
    return len(gone)


def refresh(session: Session, campaign_id: int, sources: dict) -> int:
    """Before the user runs an old search again. Returns how many old matches made way."""
    camp = session.get(Campaign, campaign_id)
    if not camp or camp.mode == "audience" or not camp.profile_json:
        return 0
    profile = TargetProfile.model_validate_json(camp.profile_json)
    if profile.reading >= READING or not session.exec(select(Organisation.id).where(Organisation.campaign_id == campaign_id)).first():
        return 0
    camp.profile_json = read_again(camp, profile, sources).model_dump_json()
    session.add(camp)
    session.commit()
    return make_way(session, campaign_id)
