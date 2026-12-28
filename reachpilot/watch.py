"""Standing searches: while the app is running, a search with a bell looks for new matches once a day and tells only what is new."""

import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, func, select

from reachpilot.models import Campaign, Organisation
from reachpilot.pipeline import search_in_turn

log = logging.getLogger(__name__)
EVERY = timedelta(hours=20)  # a bit less than a day, so that the time of day does not creep
LOOK = 15 * 60.0  # seconds between two looks at the clock


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # SQLite returns times without a zone


def due(session: Session, at: datetime | None = None) -> list[int]:
    """Searches whose turn it is. A run by hand counts too."""
    limit = ((at or now()) - EVERY).isoformat()
    ask = select(Campaign.id).where(Campaign.watch, Campaign.status == "ready", Campaign.mode != "audience", Campaign.last_run < limit)
    return list(session.exec(ask.order_by(Campaign.last_run)))


def fresh(session: Session) -> list[tuple[Campaign, int]]:
    """Standing searches with matches the user has not seen yet."""
    ask = (
        select(Campaign, func.count(Organisation.id))
        .join(Organisation, Organisation.campaign_id == Campaign.id)
        .where(Campaign.watch, Campaign.seen != "", Organisation.found > Campaign.seen)
        .group_by(Campaign.id)
        .order_by(Campaign.id.desc())
    )
    return [(camp, n) for camp, n in session.exec(ask)]


def run_due(app) -> int:
    """For every user, each in a database of their own."""
    if not (spaces := getattr(app.state, "spaces", None)):
        return _run_due(app)
    done = 0
    for space in spaces.all():
        done += _run_due(space)
        space.state.engine.dispose()  # whoever is not here needs no open files
    return done


def _run_due(app) -> int:
    with Session(app.state.engine) as session:
        ids = due(session)
        for campaign_id in ids:  # one after the other: the language model can only do one thing at a time
            log.info("standing search %s", campaign_id)
            camp = session.get(Campaign, campaign_id)
            camp.batch_approved, camp.progress = False, ""  # what is found now needs an approval of its own
            session.add(camp)
            session.commit()
            search_in_turn(session, campaign_id, app)
    return len(ids)


def start(app) -> threading.Event:
    """A quiet thread for as long as the app runs. Setting the returned event ends it."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(LOOK if ran else 60.0):
            try:
                run_due(app)
            except Exception:  # a busy database or a missing network must not end the watch
                log.exception("standing searches failed")
            ran.append(True)

    ran: list[bool] = []
    threading.Thread(target=loop, daemon=True, name="standing-searches").start()
    return stop
