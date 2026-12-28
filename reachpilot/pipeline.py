"""Campaign run: profile -> sources -> dedupe -> research -> score -> drafts. And sending."""

import json
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from reachpilot.addresses import find_address, from_tags
from reachpilot.agent.fit import Fit, check_fit, is_excluded, map_proof, weight_of
from reachpilot.agent.research import OrgFacts, Reading, ResearchResult, contacts_in, extract_facts, read_pages
from reachpilot.agent.skim import skim
from reachpilot.agent.triage import sort_titles, suggest_terms
from reachpilot.concepts import get, usual_places
from reachpilot.dedupe import all_keys, call_title, dedupe_key, every_firm_once, merge_candidates, name_key, same_house, slug
from reachpilot.desk import blocked_keys, note, set_due, set_state, track_of
from reachpilot.embed import Embedder, fold
from reachpilot.facts import knows
from reachpilot.firm import Firm, sender_of
from reachpilot.food import narrowed, on_the_menu
from reachpilot.homepage import IMPRINT, find_homepage, spelled
from reachpilot.live import CHOSEN, FITS, NAMES, OUT, READ, Board
from reachpilot.llm.turns import behind
from reachpilot.me import Me
from reachpilot.models import Campaign, Contact, Document, Feedback, FitResult, Message, Organisation, Research, Score, Track
from reachpilot.named import OFFICES, family, kinds_in, may_have
from reachpilot.occasions import headline
from reachpilot.opendata import NotYet
from reachpilot.path import person_of
from reachpilot.people import decision_makers, hello
from reachpilot.power import HINT, on_battery
from reachpilot.profile import READING, TargetProfile, build_profile
from reachpilot.quick import (
    FEW,
    ORDER_SECONDS,
    PAGES,
    READ_SECONDS,
    SEEK_SECONDS,
    SKIM_SECONDS,
    STUDENTS,
    Hurry,
    Places,
    neighbours,
    read_each,
    sort_by_topic,
    sort_by_words,
)
from reachpilot.rag import retrieve
from reachpilot.ranking import Ranker, features, org_text, prefilter_score
from reachpilot.send.policy import ALLOWED_EMAIL_BASIS, check_send, decide_channel
from reachpilot.services import Services
from reachpilot.sources.base import Candidate
from reachpilot.sources.csv_import import CSVSource
from reachpilot.sources.exact import EXACT, rules_of
from reachpilot.sources.own_map import matches
from reachpilot.turns import Busy
from reachpilot.web.fetcher import start_url
from reachpilot.web.site import SHARED_DOMAINS, page_of, registrable_domain
from reachpilot.writer import write_message

log = logging.getLogger(__name__)
UNPROVEN = 0.7  # a must-have nobody could confirm ranks behind matches where it is proven
WORTH_WRITING = 0.45  # fit value from which facts and a message are prepared right away
ORDER = {"exact": 0, "related": 1, "different": 2}
MAX_TITLES = 60  # titles the model reads per search, about 8 seconds per 10
READERS = 6  # websites read at the same time
RARE = 5  # with fewer places of a rare kind the search also asks the usual ones
TRAVELS = 100  # km that a firm drives to a building site, if there is hardly any tender nearby
NEARBY, FARTHEST = 10, 50  # km around a town. Who asks for less than ten wants something close by and gets nothing farther
WEEKLY = {"sport", "school", "course", "social"}  # nobody trains that far away: shown only if there is nothing at all, but some trips are worth it
TRIPS = {"Skigebiet", "Rodelbahn", "Wasserskianlage", "Pferderennbahn", "Kutschfahrten", "Ballonfahrten", "Flugschule", "Ferienlager", "Paintball"}
ASK_THERE = dict.fromkeys(
    ("Zulassungsstelle", "Ausländerbehörde", "Jugendamt", "Sozialamt", "Gesundheitsamt", "Veterinäramt", "Jobcenter", "Stadtwerke"), "Rathaus"
) | {"Bereitschaftspraxis": "Notaufnahme", "Mieterverein": "Verbraucherzentrale"}
CLOSE_BY = OFFICES | {"Mieterverein", "Bereitschaftspraxis", "Notaufnahme"}  # those of another county are not in charge or too far away
TOWN_HALL = re.compile(r"rathaus|(?:stadt|gemeinde|kreis)verwaltung|b(?:ü|ue)rger(?:amt|b(?:ü|ue)ro|service)$|landratsamt|kreishaus", re.I)
IN_TOWN = 15  # km
FOR_A_CHILD = re.compile(r"\b(?:kind|kinder|kindern|kindes|baby|babys|saeugling\w*|sohn|tochter|enkel\w*|jugendlich\w*|teenager)\b|kinder")
CHILDREN_ONLY = re.compile(r"kinder(?!wunsch)(?!.*erwachsen)|p(?:ä|ae)diat", re.I)
NEAR_ENOUGH = "Weiter weg als nötig: In der Nähe gibt es genug"
ANY_FACTORY = re.compile(r'\["man_made"~"[^"]*\(works\)[^"]*",i\]')  # it may make circuit boards or biscuits
SCARCE, AFAR = 3, 100  # with fewer places of a kind within fifty km, the nearest ones within a hundred are shown too
POOL = 400  # candidates taken from each source before the shortlist
TO_A_FIRM = ("sponsors", "donate", "investors", "suppliers")  # bases of goals where somebody decides for all branches of a firm
ASKING = 9.0  # seconds within which the map, the job boards and the open data have to answer a quick search
LOOKING = 11.0  # seconds after which a quick search stops looking behind start pages: reading and checking has to fit into twenty
DONE = 16.0  # and after which nobody waits for a website any more. Who has not answered by then would hardly have answered in time


def _log(session: Session, camp: Campaign, line: str, progress: Callable[[str], None] | None) -> None:
    camp.progress = (camp.progress + "\n" + line).strip()[-4000:]
    session.add(camp)
    session.commit()
    if progress:
        progress(line)


NOT_FOR_CUSTOMERS = "Im Kundenmodus ist diese Quelle aus, denn ihre Regeln erlauben keine Arbeit für Kunden"
PLACES = {"map": "openstreetmap", "awards": "vergabe", "research": "cordis", "calls": "ausschreibungen"}


_ASKED = ThreadPoolExecutor(max_workers=16, thread_name_prefix="source")


def _timely(find: Callable, until: float) -> Callable:
    """A source that hangs must not hold up the search: whoever waits for matches gets what the others have found."""

    def ask(profile: TargetProfile, limit: int) -> list[Candidate]:
        return _ASKED.submit(find, profile, limit).result(timeout=max(3.0, until - time.monotonic()))

    return ask


def _sources_for(camp: Campaign, profile: TargetProfile, services: Services) -> list:
    if camp.mode == "job_application" and not profile.from_map:
        names = ["arbeitsagentur", "arbeitnow"]
    else:
        names = [PLACES[x] for x in profile.sources if x in PLACES] or ["openstreetmap"]
        if not profile.regions and camp.csv_text:
            names = []
        elif not profile.industries and len(names) > 1:  # the map needs a kind of business, the open data do not
            names = [n for n in names if n != "openstreetmap"]
    out = [services.sources[n] for n in names if n in services.sources]
    if camp.csv_text and camp.mode != "job_application":
        out.append(CSVSource(text=camp.csv_text))
    return out


def _contact_key(kind: str, value: str) -> tuple[str, str]:
    """'+49 (0) 69 123' and '069 123' are the same number."""
    if kind != "phone":
        return kind, value.lower()
    digits = re.sub(r"\D", "", value.replace("(0)", ""))
    return kind, re.sub(r"^(0049|49|0)", "", digits)


def _basis(camp: Campaign) -> str | None:
    """Why an email may be written. A private person asking for a quote does not advertise; a firm looking for partners may well do."""
    if camp.mode == "job_application":
        return "job_posting"
    return "inquiry_request" if camp.mode == "inquiry" and get(camp.concept, camp.mode).who == "person" else None


def _address(cand: Candidate, text: str, sources: dict) -> tuple[str, str]:
    """Postal address and where it was found."""
    row = {k: cand.raw.get(k) or "" for k in ("street", "postcode", "city")}
    own = f"{row['street']}, {row['postcode']} {row['city']}" if all(row.values()) else ""
    if known := own or from_tags(cand.raw):
        return known, cand.source_url
    locate, told = getattr(sources.get(cand.source), "locate", None), cand.raw.get("on_map") or {}
    on_map = told.get("address") or (locate(cand) if locate else "")
    found = find_address(text, on_map, cand.city)
    return found, told.get("page") or cand.source_url if found == on_map else cand.website or cand.source_url


def _first_contacts(reading: Reading, camp: Campaign) -> OrgFacts:
    """Every match gets its contacts at once, also those nobody writes to yet."""
    found = contacts_in(reading, camp.mode == "job_application")
    return OrgFacts(summary="", emails=found.emails, phones=found.phones, contact_form_url=found.form)


# Every imprint has to name them, but nobody there buys, hires or answers an enquiry.
_NOT_FOR_US = re.compile(
    r"^(datenschutz|dsb|privacy|poststelle|(verbraucher)?schlichtung\w*|ombuds\w*|abuse|noreply|no-reply)([.@-]|$)|@bafin\.de$", re.I
)


def _own_emails(emails: list[str], *websites: str | None) -> list[str]:
    """An imprint often names the web agency too. If the organisation has an address at its own domain, only that one counts.

    websites: the known address and the one it led to, because companies get new names."""
    homes = {registrable_domain(w) for w in websites if w} - SHARED_DOMAINS
    useful = [e for e in emails if not _NOT_FOR_US.search(e)] or [e for e in emails if registrable_domain(e.split("@")[-1]) in homes]
    return [e for e in useful if registrable_domain(e.split("@")[-1]) in homes] or useful


def _contacts_for(
    org_id: int,
    cand: Candidate,
    facts: OrgFacts | None,
    basis: str | None,
    sources: list[str],
    place: tuple[str, str] = ("", ""),
    people: list[tuple[str, str]] = (),
    people_from: str = "",
) -> list[Contact]:
    """sources: the pages read. place: postal address and where it was found. people: who runs the company, from its imprint."""
    found: dict[tuple[str, str], Contact] = {}

    def add(kind: str, value: str | None, src: str, basis: str) -> None:
        if not value:
            return
        if kind == "email" and registrable_domain(value.split("@")[-1]) in SHARED_DOMAINS:
            return  # job board / applicant-tracking addresses are not the employer
        if _contact_key(kind, value) not in found:
            found[_contact_key(kind, value)] = Contact(organisation_id=org_id, kind=kind, value=value, source_url=src, legal_basis=basis)

    def of(own: str) -> str:
        return own if own != "none" and basis != "job_posting" else basis or "none"

    add("email", cand.email, cand.source_url, of(cand.legal_basis))
    add("phone", cand.phone, cand.source_url, cand.legal_basis)
    for extra in cand.extra_contacts:
        add(extra["kind"], extra["value"], extra.get("source_url", ""), of(extra.get("legal_basis", "none")))
    add("address", *place, "none")
    for name, role in people:
        add("person", f"{name}, {role}", people_from, "none")
    if occasion := cand.raw.get("occasion"):
        if occasion["kind"] == "call":  # public bodies want offers on their own way, never by letter or mail
            add("form", occasion.get("documents") or occasion["link"], occasion["link"], "none")
    if facts:
        site = sources[0] if sources else cand.source_url
        for e in _own_emails(facts.emails, cand.website, *sources[:1]):
            add("email", e, site, basis or "none")
        for p in facts.phones:
            add("phone", p, site, "none")
        add("form", facts.contact_form_url, facts.contact_form_url or site, "none")
    if basis == "job_posting":  # apply through the posting itself when nothing else is known
        if cand.source != "openstreetmap":
            add("form", cand.raw.get("job_url") or cand.source_url, cand.source_url, "job_posting")
    out, many = [], {"phone": 3, "email": 4}  # a health centre lists every doctor: nobody needs eight numbers
    for contact in found.values():
        many[contact.kind] = many.get(contact.kind, 9) - 1
        if many[contact.kind] >= 0:
            out.append(contact)
    return out


def run_campaign(
    session: Session, campaign_id: int, services: Services, limit: int | None = None, progress: Callable[[str], None] | None = None
) -> None:
    """limit: how many organisations are read in full; default is the number chosen in the profile."""
    camp = session.get(Campaign, campaign_id)
    camp.status, camp.last_run = "running", datetime.now(UTC).replace(tzinfo=None).isoformat()
    _log(session, camp, "Start", progress)
    if getattr(services.llm, "free", False) and on_battery():
        _log(session, camp, HINT, progress)
    try:
        _run(session, camp, services, limit, progress)
        camp.status = "ready"
        _log(session, camp, "Fertig", progress)
    except Exception as e:  # never leave a campaign stuck in "running"
        session.rollback()
        camp = session.get(Campaign, campaign_id)
        camp.status = "failed"
        _log(session, camp, f"Abgebrochen: {type(e).__name__}: {e}", progress)


def search_in_turn(session: Session, campaign_id: int, app) -> None:
    """The same, but a few searches at a time over all users. The others wait and are told so."""

    def wait(ahead: int) -> None:
        _log(session, session.get(Campaign, campaign_id), f"Gerade suchen auch andere. Vor dir: {ahead}", None)

    try:
        with app.state.turns.turn(getattr(app.state, "who", ""), wait):
            if session.get(Campaign, campaign_id):  # it may have been deleted while it waited
                session.expire_on_commit = False  # every line of the log is a commit, and nobody else changes what is being found right now
                run_campaign(session, campaign_id, app.state.services)
    except Busy as e:
        camp = session.get(Campaign, campaign_id)
        camp.status = "failed"
        _log(session, camp, str(e), None)
    finally:
        session.expire_on_commit = True
        session.expire_all()  # from here on the user may have written something in between


class _Abort(Exception):
    pass


def _run(session: Session, camp: Campaign, services: Services, limit: int | None, progress) -> None:
    try:
        if camp.profile_json:
            profile = TargetProfile.model_validate_json(camp.profile_json)
        else:
            profile = build_profile(camp.description, camp.mode, services.llm)
            camp.profile_json = profile.model_dump_json()
        if profile.reading < READING and not session.exec(select(Organisation.id).where(Organisation.campaign_id == camp.id)).first():
            profile.reading = READING
            camp.profile_json = profile.model_dump_json()
        _log(session, camp, f"Zielprofil: {profile.offer_summary}", progress)
        # what would only be nice narrows nothing: whoever introduces themselves to the neighbours does not mean cafés with regional food
        said = " , ".join([profile.offer_summary if camp.mode == "inquiry" else "", *profile.must_have, *profile.keywords])
        if (kinds := narrowed(profile.industries, said, freely=camp.mode == "inquiry")) != profile.industries:
            profile.industries = kinds  # whoever writes "persisches Restaurant" among the needs wants no other restaurants at all
            camp.profile_json = profile.model_dump_json()
            _log(session, camp, f"Gesucht wird: {', '.join(kinds)}", progress)
    except Exception as e:
        raise _Abort(f"Zielprofil fehlgeschlagen: {e}") from e

    limit, began = limit or profile.max_results, time.monotonic()
    fast = services.quick and not profile.thorough
    board = services.live.start(camp.id)
    matcher = Hurry(services.matcher, 2.5) if fast and services.matcher else None
    cands: list[Candidate] = []
    sources_now = _sources_for(camp, profile, services)
    if services.business and not sources_now:
        _log(session, camp, NOT_FOR_CUSTOMERS, progress)
    for src in sources_now:
        try:
            find = getattr(src, "search_quick", src.search) if fast else src.search
            if fast and not profile.supply:
                find = _timely(find, began + ASKING)
            found = find(profile, POOL)
            _log(session, camp, f"{src.name}: {len(found)} Treffer", progress)
            if src.name == "openstreetmap" and len(found) < FEW and NEARBY <= profile.radius_km < FARTHEST:
                found += _farther(session, camp, profile, find, found, progress)
            elif hasattr(src, "file") and profile.radius_km < FARTHEST and any(knows(w) for w in profile.must_have):
                found += _proven_farther(session, camp, profile, find, found, progress)
            if src.name in ("ausschreibungen", "vergabe") and len(found) < RARE and NEARBY <= profile.radius_km < TRAVELS and not profile.supply:
                found += _farther(session, camp, profile, find, found, progress, TRAVELS)
            if src.name == "openstreetmap":
                _others_have_to_show_it(profile, found)
            if src.name == "openstreetmap" and len(found) < RARE and (others := _others(camp, profile)):
                found += _ask_others(session, camp, profile, others, find, found, progress)
            if hasattr(src, "file") and 2 * NEARBY < profile.radius_km < AFAR:
                found += _from_afar(session, camp, profile, find, found, progress)
            if src.name == "openstreetmap" and camp.mode == "inquiry":
                found += _ask_the_town_hall(session, camp, profile, find, found, progress)
                found = _for_adults(camp, profile, found)
            if profile.keywords and found and found[0].raw.get("occasion"):
                found = sort_by_topic(profile.keywords, found, matcher)
                _log(session, camp, f"{len(found)} davon passen zum Thema {', '.join(profile.keywords[:3])}", progress)
            if found and found[0].raw.get("_partial"):
                _log(session, camp, "Die Karte antwortet gerade langsam. Das ist eine Auswahl, eine spätere Suche findet mehr", progress)
            cands += found
        except NotYet as e:
            _log(session, camp, str(e), progress)
        except TimeoutError:
            _log(session, camp, f"{src.name}: antwortet gerade nicht", progress)
        except Exception as e:  # one failing source must not stop the run
            _log(session, camp, f"{src.name}: Fehler ({type(e).__name__}: {e})", progress)

    board.found(cands, (profile.regions or [""])[0], profile.radius_km)
    blocked = blocked_keys(session)  # whoever objected once never comes up again
    cands = [c for c in cands if not ({name_key(c)} | all_keys(c)) & blocked]
    existing = set()
    for o in session.exec(select(Organisation).where(Organisation.campaign_id == camp.id)):
        existing |= {o.dedupe_key, o.name_key}
    if camp.mode == "job_application" and not profile.from_map:
        if fast:
            sort_by_words(profile, cands, matcher)
            fits = [c for c in cands if c.match != "different"]
            exact = sum(c.match == "exact" for c in fits)
            line = f"Titel verglichen: {len(cands)} gelesen, {exact} passen genau, {len(cands) - len(fits)} aus anderen Bereichen entfernt"
            _log(session, camp, line, progress)
            cands = fits
            students = fold(profile.employment_type) in STUDENTS  # their titles were compared by field already: only the distance can help
            if len({name_key(c) for c in fits}) < FEW and (near := profile.job_titles if students else neighbours(profile.job_titles)):
                cands += _next_door(session, camp, profile, near, fits, services, matcher, progress)
        else:
            cands = _sort_and_extend(session, camp, profile, cands, services, limit, progress)
    # best first, so that merging keeps the best posting of each employer and the limit cuts the weakest
    kept = [c for c in cands if not is_excluded(profile, c)]
    if len(kept) < len(cands):
        _log(session, camp, f"{len(cands) - len(kept)} Treffer durch deine Ausschlüsse entfernt", progress)
    cands = kept
    if again := _news(session, camp, profile, cands, services):
        _log(session, camp, f"Bekannte Treffer mit neuem Anlass: {again}", progress)
    pool = [c for c in shortlist(cands, profile, services) if not (all_keys(c) & existing)]
    with_reason = [c for c in pool if c.raw.get("occasion")]
    pool = [c for c in pool if not c.raw.get("occasion")]
    if camp.mode == "sales" or profile.from_map or get(camp.concept, camp.mode).base in TO_A_FIRM:
        pool = every_firm_once(pool)
    if len(pool) > limit and any(c.source == "openstreetmap" for c in pool):
        _log(session, camp, "Ich überfliege die Startseiten und suche nach dem, was dir wichtig ist", progress)
        pool, read, good = skim(
            pool,
            profile,
            services.fetcher,
            **({"seconds": SKIM_SECONDS, "until": began + LOOKING} if fast else {}),
            seen=lambda c, good: board.mark(c, NAMES if good else READ),
        )
        if read:
            _log(session, camp, f"{read} Startseiten überflogen, {good} davon nennen, was du brauchst", progress)
    pool = _in_turn(with_reason, pool)
    new = pool[: limit * 3 // 2] if profile.supply else pool[:limit]
    for cand in new:
        board.mark(cand, CHOSEN)
    _log(session, camp, f"{min(len(new), limit)} neue Organisationen", progress)
    if len(pool) > len(new):
        _log(session, camp, f"Vorauswahl: die {len(new)} besten von {len(pool)} werden genau geprüft", progress)
    if len(new) > limit:
        _log(session, camp, f"Die {limit} besten mit Anschrift kommen in den Bericht", progress)

    # first check everyone, so that the ranking is visible early; then write, best match first
    session.commit()
    to_write = []
    sources = services.sources
    if fast:
        seconds = SEEK_SECONDS if any(c.raw.get("occasion") for c in new) else READ_SECONDS
        seconds = max(3.5, min(seconds, DONE - (time.monotonic() - began)))
        if profile.supply and services.business:
            seconds = ORDER_SECONDS
        places = Places(new, services.sources, max(READ_SECONDS, seconds - 1.5))
        readings = read_each(new, lambda c, until: _read(c, profile, services, ask_model=False, until=until), services.fetcher, seconds)
        sources = {name: places for name in services.sources}
        if profile.supply:
            readings = _with_address(readings, new, limit, sources)
    else:
        readings = zip(new, _read_all(new, profile, services), strict=True)
    homes: dict[str, list[Candidate]] = {}  # start page -> whose it is
    for cand, reading in readings:
        try:
            read = reading.result()
            if cand.raw.get("occasion") and dedupe_key(cand) in existing:  # known only since its website was found
                continue
            home = page_of(read.pages[0].url if read.pages else cand.website)  # some websites do not want to be read, but their address says enough
            if home and not call_title(cand):  # two banks have merged, and both old addresses lead to the same website
                others = homes.setdefault(home, [])
                if twin := next((c for c in others if c.name != cand.name and (camp.mode == "sales" or same_house(c, cand))), None):
                    _log(session, camp, f"{cand.name}: gleiche Website wie {twin.name}", progress)
                    continue
                others.append(cand)
            item = _check(session, camp, profile, cand, read, services, sources, fast, matcher)
            _show(session, camp, cand, board)
            if item:
                to_write.append(item)
            _log(session, camp, f"✓ {cand.name}", progress)
        except Exception as e:  # one organisation must not stop the run
            session.rollback()
            _log(session, camp, f"✗ {cand.name}: {type(e).__name__}: {e}", progress)
    if any(c.raw.get("_afar") for c in cands):
        _no_farther_than_needed(session, camp)
    rescore_campaign(session, camp.id)

    to_write = sorted(to_write, key=lambda x: -x[0])[: None if fast else profile.max_drafts]  # without the model a text costs nothing
    if to_write:
        if fast:
            _log(session, camp, f"Prüfung fertig. Nachrichten ({len(to_write)}) werden zusammengestellt", progress)
        else:
            _log(session, camp, f"Prüfung fertig. Jetzt schreibt die KI Nachrichten ({len(to_write)}), die besten Treffer zuerst", progress)
    for _, org, cand, reading in to_write:
        try:
            _write_up(session, camp, org, profile, cand, reading, services, quick=fast)
            _log(session, camp, f"✉ {cand.name}", progress)
        except Exception as e:
            session.rollback()
            _log(session, camp, f"✗ {cand.name}: {type(e).__name__}: {e}", progress)
    rescore_campaign(session, camp.id)


def _with_address(readings, ranked: list[Candidate], most: int, sources: dict) -> list[tuple[Candidate, Future[Reading]]]:
    """A customer pays for letters. Companies without an address give way to the next best, as long as there are any."""
    place = {id(c): n for n, c in enumerate(ranked)}

    def known(cand: Candidate, job: Future[Reading]) -> bool:
        return job.exception() is None and bool(_address(cand, job.result().text, sources)[0])

    return sorted(readings, key=lambda x: (not known(*x), place[id(x[0])]))[:most]


def _since(occasion: dict) -> str:
    return occasion.get("day") or occasion.get("start") or ""


def _news(session: Session, camp: Campaign, profile: TargetProfile, cands: list[Candidate], services: Services) -> int:
    """A company from an earlier run has won another contract: the match stays with its whole history and comes up again as new."""
    known: dict[str, Organisation] = {}
    for org in session.exec(select(Organisation).where(Organisation.campaign_id == camp.id)):
        if '"occasion"' in org.raw_json:
            known |= dict.fromkeys({org.dedupe_key, org.name_key} - {""}, org)
    over = set(session.exec(select(Track.organisation_id).where(Track.state.in_(("won", "lost"))))) if known else set()
    count = 0
    for cand in cands if known else []:
        new, org = cand.raw.get("occasion"), next((known[k] for k in all_keys(cand) if k in known), None)
        if not new or not org or org.id in over:  # a no stays a no
            continue
        raw = json.loads(org.raw_json)
        old = raw["occasion"]
        if new["kind"] != old["kind"] or _since(new) <= _since(old):
            continue
        org.raw_json = json.dumps(raw | {k: v for k, v in cand.raw.items() if v}, ensure_ascii=False, default=str)
        org.source_url, org.found = cand.source_url, datetime.now(UTC).replace(tzinfo=None).isoformat()
        session.add(org)
        note(session, org.id, "occasion", f"Neuer Anlass: {headline(new)}")
        if track_of(session, org.id).state == "contacted":  # there is no better day to ask again
            set_due(session, org.id, date.today().isoformat())
        fit = session.exec(select(FitResult).where(FitResult.organisation_id == org.id)).first()
        if fit and fit.data_json:
            judged = Fit.model_validate_json(fit.data_json)
            judged.value = min(judged.value * weight_of(new) / weight_of(old), 1.0)
            fit.data_json = judged.model_dump_json()
            session.add(fit)
        session.commit()
        msg = session.exec(select(Message).where(Message.organisation_id == org.id)).first()
        if msg and msg.status == "draft" and not msg.edited:
            row = session.exec(select(Research).where(Research.organisation_id == org.id)).first()
            facts = OrgFacts.model_validate_json(row.facts_json) if row and len(row.facts_json) > 2 else None
            text = _compose(session, camp, org, profile, _candidate(session, org), facts, "", services, quick=True)
            if text.status == "draft":
                msg.subject, msg.body, msg.call_script = text.subject, text.body, text.call_script
                msg.form_text, msg.linkedin_text = text.form_text, text.linkedin_text
                session.add(msg)
                session.commit()
        count += 1
    return count


def _show(session: Session, camp: Campaign, cand: Candidate, board: Board) -> None:
    """Puts a judged match on the moving radar, with the score of this moment."""
    org = session.exec(select(Organisation).where(Organisation.campaign_id == camp.id, Organisation.source_url == cand.source_url)).first()
    fit = session.exec(select(FitResult).where(FitResult.organisation_id == org.id)).first() if org else None
    if not org:
        return
    judged = Fit.model_validate_json(fit.data_json) if fit and fit.data_json else None
    met = sum(c["verdict"] in ("yes", "likely") for c in judged.criteria) if judged else 0
    more = {"org": org.id, "title": org.title, "city": org.city, "reason": judged.reason if judged else ""}
    more |= {"score": round(judged.value, 3) if judged else 0.0, "met": met, "asked": len(judged.criteria) if judged else 0}
    board.mark(cand, OUT if judged and judged.rejected else FITS, **more)


def _in_turn(a: list[Candidate], b: list[Candidate]) -> list[Candidate]:
    """Matches from two kinds of sources take turns, so that neither pushes the other off the list."""
    n = min(len(a), len(b))
    return [c for pair in zip(a[:n], b[:n], strict=True) for c in pair] + a[n:] + b[n:]


def shortlist(cands: list[Candidate], profile: TargetProfile, services: Services) -> list[Candidate]:
    """Best first and every organisation once."""

    def worth(c: Candidate) -> float:
        occasion = c.raw.get("occasion")
        return occasion["strength"] if occasion else prefilter_score(profile, c, services.embedder)

    proven = {id(c): map_proof(profile, c) if c.source == "openstreetmap" and profile.must_have else 0 for c in cands}
    order = {id(c): (c.source != "csv", not c.raw.get("names"), ORDER.get(c.match, 1), -proven[id(c)], -worth(c)) for c in cands}
    return merge_candidates(sorted(cands, key=lambda c: order[id(c)]))


def _others(camp: Campaign, profile: TargetProfile) -> list[str]:
    """The usual kinds of places of the goal, when somebody asked for a rarer one by name: a gym may have a court for badminton, and an internist may
    know about hormones. But no advice centre is an immigration office."""
    if camp.mode != "inquiry" or len(profile.industries) != 1 or not rules_of(profile.industries[0]):
        return []
    rare = EXACT.get(fold(profile.industries[0]))
    usual = get(camp.concept, camp.mode).industries or usual_places(camp.concept)
    if rare.name in CLOSE_BY:  # every practice names the doctor on call, and is none
        return []
    return [i for i in usual if i not in profile.industries and (may_have(i, rare) or family(i) == "health")]


def _ask_others(
    session: Session, camp: Campaign, profile: TargetProfile, others: list[str], find, have: list[Candidate], progress
) -> list[Candidate]:
    """Whoever offers it without being called so has to show it on the website: the rare kind becomes a need."""
    thing, known = profile.industries[0], {c.source_url for c in have}
    if not any(slug(thing) in slug(need) for need in profile.must_have):  # "Brazilian Jiu Jitsu" says it already
        profile.must_have = [*profile.must_have, thing]
        camp.profile_json = profile.model_dump_json()
    try:
        more = [c for c in find(profile.model_copy(update={"industries": others}), POOL) if c.source_url not in known]
    except Exception as e:  # the few that were found are still good
        log.warning("other kinds not asked: %s", e)
        return []
    if more:
        _log(session, camp, f"Auf der Karte stehen nur wenige. Ich frage auch: {', '.join(others)}", progress)
    for cand in more:
        cand.raw["_instead"] = thing  # nobody is shown who says nothing about it
    return more


def _for_adults(camp: Campaign, profile: TargetProfile, found: list[Candidate]) -> list[Candidate]:
    """An adult gets no hormones from a paediatrician, even if the website speaks of endocrinology."""
    kinds = [k for k in profile.industries if rules_of(k) and family(k) == "health"]
    if not kinds or FOR_A_CHILD.search(fold(" ".join([camp.description, *profile.industries, *profile.must_have, *profile.nice_to_have]))):
        return found

    def children_only(c: Candidate) -> bool:
        fields = {f.strip() for f in str(c.raw.get("healthcare:speciality") or "").split(";")}
        return bool(CHILDREN_ONLY.search(c.name)) or fields <= {"paediatrics", "pediatrics", "child_psychiatry"}

    return [c for c in found if not children_only(c)]


def _others_have_to_show_it(profile: TargetProfile, found: list[Candidate]) -> None:
    """Hypnosis was asked for, and the psychotherapists come along because some of them offer it: whoever does not say so is left out."""
    rare = [k for k in profile.industries if rules_of(k)]
    if profile.mode != "inquiry" or len(rare) != 1:
        return
    thing = next((w for w in profile.must_have if any(k == rare[0] for k, _, _ in kinds_in(fold(w)))), "")
    if thing:
        rules = [r for r in rules_of(rare[0]) if not ANY_FACTORY.fullmatch(r)]
        for cand in found:
            if not any(matches(r, cand.raw) for r in rules):
                cand.raw["_instead"] = thing


def _ask_the_town_hall(session, camp: Campaign, profile: TargetProfile, find, have: list[Candidate], progress) -> list[Candidate]:
    """The office of the next county is not in charge. If the map knows none here, the town hall knows where it is."""
    office = profile.industries[0] if len(profile.industries) == 1 else ""
    if office not in ASK_THERE or profile.must_have or any((c.distance_km or 0) <= IN_TOWN for c in have):
        return []
    there = ASK_THERE[office]
    try:
        halls = find(profile.model_copy(update={"radius_km": IN_TOWN, "industries": [there]}), POOL)
    except Exception as e:  # what was found is still good
        log.warning("%s not asked: %s", there, e)
        return []
    known = {c.source_url for c in have}
    halls = [c for c in halls if there != "Rathaus" or c.raw.get("amenity") == "townhall" or TOWN_HALL.search(c.name)]
    more = sorted((c for c in halls if c.source_url not in known), key=lambda c: c.distance_km or 0)[:SCARCE]
    if more:
        _log(session, camp, f"{office} steht hier nicht auf der Karte. Wer weiterhilft: {there}", progress)
    return more


def _from_afar(session, camp: Campaign, profile: TargetProfile, find, have: list[Candidate], progress) -> list[Candidate]:
    """Within fifty kilometres the map knows hardly any well driller. The nearest ones beyond are worth more than an empty page."""
    rare = [k for k in profile.industries if rules_of(k)]
    if not rare or camp.mode != "inquiry" or any(k in CLOSE_BY for k in rare):
        return []
    enough = 1 if any(family(k) in WEEKLY and k not in TRIPS for k in rare) else SCARCE
    on_the_map = any(knows(w) for w in profile.must_have)

    def right(c: Candidate) -> bool:
        return map_proof(profile, c) > 0 if on_the_map else "_instead" not in c.raw

    if sum(map(right, have)) >= enough:
        return []
    known = {c.source_url for c in have}
    try:
        wider = find(profile.model_copy(update={"radius_km": AFAR, "industries": rare}), POOL)
    except Exception as e:  # what is nearby is still good
        log.warning("search from afar failed: %s", e)
        return []
    more = sorted((c for c in wider if c.source_url not in known and right(c)), key=lambda c: c.distance_km or 0)[:SCARCE]
    for cand in more:
        cand.raw["_afar"] = True
    if more:
        _log(session, camp, f"Bis {FARTHEST} km gibt es davon kaum etwas, deshalb auch bis {AFAR} km gesucht ({len(more)} weitere)", progress)
    return more


def _no_farther_than_needed(session: Session, camp: Campaign) -> None:
    """The websites nearby have been read, and some of them offer it although the map did not say so: then nobody has to drive eighty kilometres."""
    both = select(Organisation, FitResult).join(FitResult, FitResult.organisation_id == Organisation.id)
    near, afar = 0, []
    for org, fit in session.exec(both.where(Organisation.campaign_id == camp.id)).all():
        judged = Fit.model_validate_json(fit.data_json) if fit.data_json else None
        if not judged or judged.rejected:
            continue
        if '"_afar": true' in org.raw_json:
            afar.append((judged.value, fit, judged))
        elif all(c["verdict"] in ("yes", "likely") for c in judged.criteria):
            near += 1
    for _, fit, judged in sorted(afar, key=lambda x: -x[0])[max(0, SCARCE - near) :]:
        fit.data_json = judged.model_copy(update={"rejected": True, "value": 0.1, "reason": NEAR_ENOUGH}).model_dump_json()
        session.add(fit)
    session.commit()


def _farther(session, camp: Campaign, profile: TargetProfile, find, have: list[Candidate], progress, most: int = 0) -> list[Candidate]:
    """The open map knows few tradespeople, and they drive to their customers. The nearer ones still come first."""
    km = min(most or FARTHEST, max(25, 2 * profile.radius_km))
    known = {c.source_url for c in have}
    try:
        more = [c for c in find(profile.model_copy(update={"radius_km": km}), POOL) if c.source_url not in known]
    except Exception as e:  # what is nearby is still good
        log.warning("wider search failed: %s", e)
        return []
    if more:
        _log(session, camp, f"Wenig in der Nähe, deshalb auch bis {km} km gesucht ({len(more)} weitere)", progress)
    return more


def _proven_farther(session: Session, camp: Campaign, profile: TargetProfile, find, have: list[Candidate], progress) -> list[Candidate]:
    """Nobody nearby has it, as far as the map knows: then the nearest ones that do have it are worth more than another forty that may not."""
    if any(map_proof(profile, c) > 0 for c in have):
        return []
    known = {c.source_url for c in have}
    wider = find(profile.model_copy(update={"radius_km": FARTHEST}), POOL)
    more = [c for c in wider if c.source_url not in known and map_proof(profile, c) > 0][:RARE]
    if more:
        _log(session, camp, f"In der Nähe zeigt die Karte das nirgends, bis {FARTHEST} km aber {len(more)}-mal", progress)
    return more


def _next_door(
    session: Session, camp: Campaign, profile: TargetProfile, titles: list[str], have: list[Candidate], services: Services, matcher, progress
) -> list[Candidate]:
    """Hardly any posting carries this title: the same work under another name, or further away. These rank behind the exact ones."""
    farther = max(50, 2 * profile.radius_km) if titles == profile.job_titles else profile.radius_km
    wider, known = profile.model_copy(update={"job_titles": titles, "radius_km": farther}), {c.source_url for c in have}
    try:
        boards = [_timely(src.search, time.monotonic() + 6) for src in _sources_for(camp, profile, services)]
        found = [c for ask in boards for c in ask(wider, POOL) if c.source_url not in known]
    except Exception as e:  # what was found so far is still good
        log.warning("wider search failed: %s", e)
        return []
    sort_by_words(wider, found, matcher)
    good = [c for c in found if c.match == "exact"]
    for c in good:
        c.match = "related"
    also = f"bis {farther} km" if farther > profile.radius_km else ", ".join(titles)
    _log(session, camp, f"Wenig gefunden, deshalb auch gesucht: {also} ({len(good)} passende Stellen)", progress)
    return good


def _sort_and_extend(
    session: Session, camp: Campaign, profile: TargetProfile, cands: list[Candidate], services: Services, limit: int, progress
) -> list[Candidate]:
    """The model sorts out titles from other fields. If too few fit, it suggests new search words and searches once more."""

    def sort(items: list[Candidate], most: int) -> list[Candidate]:
        items = sorted(items, key=lambda c: -prefilter_score(profile, c, services.embedder))[:most]
        sort_titles(profile, items, services.llm)
        return [c for c in items if c.match != "different"]

    if not cands:
        kept: list[Candidate] = []
    else:
        kept = sort(cands, MAX_TITLES)
        exact = sum(c.match == "exact" for c in kept)
        read = min(len(cands), MAX_TITLES)
        _log(session, camp, f"KI-Vorauswahl: {read} Titel gelesen, {exact} passen genau, {read - len(kept)} aus anderen Bereichen entfernt", progress)
    if sum(c.match == "exact" for c in kept) >= limit:
        return kept
    try:
        terms = suggest_terms(profile, services.llm, [c.title or "" for c in kept if c.match == "exact"])
        if not terms:
            return kept
        more = profile.model_copy(update={"job_titles": terms[:4], "keywords": [], "industries": [], "must_have": []})
        known = {c.source_url for c in cands}
        found = [c for src in _sources_for(camp, profile, services) for c in src.search(more, POOL) if c.source_url not in known]
        found = [c for c in found if not is_excluded(profile, c)]
        extra = sort(found, MAX_TITLES // 2)
        _log(session, camp, f"Neue Suchwörter von der KI: {', '.join(terms[:4])} ({len(extra)} weitere passende Stellen)", progress)
        return kept + extra
    except Exception as e:  # the first round is good enough to go on
        log.warning("extended search failed: %s", e)
        return kept


def _check(
    session: Session,
    camp: Campaign,
    profile: TargetProfile,
    cand: Candidate,
    reading: Reading,
    services: Services,
    sources_: dict | None = None,
    fast: bool = False,
    matcher: Embedder | None = None,
) -> tuple[float, Organisation, Candidate, Reading] | None:
    """Read and judge one organisation. Returns what is needed to write to it, or None for a weak match (see write_up)."""
    org = Organisation(
        campaign_id=camp.id,
        name=cand.name,
        city=cand.city,
        website=cand.website or "",
        domain=registrable_domain(cand.website) if cand.website else "",
        title=cand.title or "",
        source=cand.source,
        source_url=cand.source_url,
        raw_json=json.dumps(cand.raw, ensure_ascii=False, default=str),
        dedupe_key=dedupe_key(cand),
        name_key=name_key(cand),
        found=datetime.now(UTC).replace(tzinfo=None).isoformat(),
    )
    session.add(org)
    session.commit()
    session.refresh(org)
    fit: Fit | None = None
    if reading.text or cand.raw.get("occasion") or profile.must_have or cand.source == "openstreetmap":  # a bar without a website is one all the same
        try:
            fit = check_fit(profile, cand, reading.text, services.llm if reading.text and not fast else None, matcher)
            if not fit.reason and (about := next((p.about for p in reading.pages if p.about), "")):
                fit.reason = f"Über sich selbst: „{about.rstrip(' .')}“"
            if not fit.reason and (menu := on_the_menu(cand.raw)):
                fit.reason = f"Küche laut Karte: {menu}"
        except Exception as e:
            log.warning("fit check failed for %s: %s", cand.name, e)
    session.add(FitResult(organisation_id=org.id, data_json=fit.model_dump_json() if fit else ""))
    sources = json.dumps([p.url for p in reading.pages])
    status = "ok" if reading.pages else "partial"
    session.add(Research(organisation_id=org.id, status=status, reason=reading.reason, facts_json="{}", sources_json=sources))
    session.add_all(
        _contacts_for(
            org.id,
            cand,
            _first_contacts(reading, camp),
            _basis(camp),
            [p.url for p in reading.pages],
            _address(cand, reading.text, sources_ or services.sources),
            *_people(reading, camp),
        )
    )
    _save_features(session, org, profile, cand, None, services)
    session.commit()
    if fit and (fit.rejected or fit.value < WORTH_WRITING):
        return None
    unproven = fit is not None and any(c["verdict"] == "unknown" for c in fit.criteria)
    return ((fit.value + fit.bonus) * (UNPROVEN if unproven else 1.0) if fit else 0.0), org, cand, reading


def _read_all(cands: list[Candidate], profile: TargetProfile, services: Services) -> list[Future[Reading]]:
    """Loads all pages in the background while the model is already judging the first ones."""

    def work(cand: Candidate) -> Reading:
        try:
            return _read(cand, profile, services, ask_model=False)
        except Exception as e:
            return Reading(reason=f"{type(e).__name__}: {e}")

    pool = ThreadPoolExecutor(max_workers=READERS)
    futures = [pool.submit(work, c) for c in cands]
    pool.shutdown(wait=False)
    return futures


def _people(reading: Reading, camp: Campaign) -> tuple[list[tuple[str, str]], str]:
    """Who runs the company, from the imprint only. Applications go to the address in the posting instead."""
    if camp.mode == "job_application":
        return [], ""
    page = next((p for p in reading.pages if IMPRINT.search(p.url) and decision_makers(p.text)), None)
    return (decision_makers(page.text), page.url) if page else ([], "")


def _on_own_map(cand: Candidate, services: Services) -> dict[str, str]:
    """What the map file on this computer says about a company the open data know by name only."""
    firm, place = getattr(services.sources.get("openstreetmap"), "firm", None), cand.raw.get("_place") or {}
    told = firm(cand.name, cand.city, cand.raw.get("postcode") or "", (place["lat"], place["lon"])) if firm and "lat" in place else {}
    if told:
        cand.raw["on_map"] = {k: told[k] for k in ("address", "page")}
        found = [{"kind": k, "value": told[k], "source_url": told["page"], "legal_basis": "none"} for k in ("phone", "email") if told[k]]
        cand.extra_contacts = [*cand.extra_contacts, *found]
    return told


PATIENT = 15  # seconds that must be left for a second try


def _read(cand: Candidate, profile: TargetProfile, services: Services, ask_model: bool = True, until: float | None = None) -> Reading:
    enrich = getattr(services.sources.get(cand.source), "enrich", None)
    for _ in range(3) if enrich and not cand.description else ():
        try:
            enrich(cand)
            break
        except Exception as e:  # the short version is still usable
            log.warning("no details for %s: %s", cand.source_url, e)
            if not until or until - time.monotonic() < PATIENT:  # only an order for a customer has the time to ask again
                break
            time.sleep(1)
    more = {"max_pages": PAGES, "until": until} if until else {}
    llm = services.llm if ask_model else None
    occasion = cand.raw.get("occasion")
    if not occasion:
        return read_pages(cand, profile, services.fetcher, llm, **more)
    if occasion["kind"] == "call":  # the notice says everything, the website of a town hall nothing about it
        return Reading()
    told = _on_own_map(cand, services)
    known = (w for w in (cand.website, told.get("website")) if w and (url := start_url(w)) and services.fetcher.get(url).ok)
    if site := next(known, ""):
        cand.website = site
    else:  # the open data name a website for every fourth company, now and then mistyped
        late = lambda: bool(until) and time.monotonic() > until  # noqa: E731
        found = find_homepage(cand.name, cand.city, services.fetcher, code=cand.raw.get("postcode", ""), enough=late)
        cand.website = found or cand.website
    if not cand.website:
        return Reading(reason="Keine Website gefunden")
    reading = read_pages(cand, profile, services.fetcher, llm, **more)
    cand.name = spelled(cand.name, reading.text)
    return reading


def _save_features(session: Session, org: Organisation, profile: TargetProfile, cand: Candidate, facts: OrgFacts | None, services: Services) -> None:
    x = features(profile, cand, facts, services.embedder)
    v = services.embedder.embed([org_text(cand, facts)])[0]
    score = session.exec(select(Score).where(Score.organisation_id == org.id)).first() or Score(organisation_id=org.id, value=0.0)
    score.features_json = json.dumps([round(float(f), 5) for f in np.concatenate([x, v])])
    session.add(score)


def _write_up(
    session: Session,
    camp: Campaign,
    org: Organisation,
    profile: TargetProfile,
    cand: Candidate,
    reading: Reading,
    services: Services,
    quick: bool = False,
) -> None:
    """Facts, contacts and a draft message for one organisation."""
    try:
        if quick:
            res = ResearchResult("ok" if reading.pages else "partial", _first_contacts(reading, camp), [p.url for p in reading.pages], reading.reason)
        else:
            res = extract_facts(cand, profile, reading, services.llm)
    except Exception as e:
        res = ResearchResult("failed", reason=f"{type(e).__name__}: {e}")
    row = session.exec(select(Research).where(Research.organisation_id == org.id)).first() or Research(organisation_id=org.id, status="")
    row.status, row.reason = res.status, res.reason
    row.facts_json = res.facts.model_dump_json() if res.facts else "{}"
    if quick:  # contacts only; polish() replaces this and thereby removes the mark
        row.facts_json = json.dumps(json.loads(row.facts_json) | {"quick": True}, ensure_ascii=False)
    row.sources_json = json.dumps(res.sources)
    session.add(row)
    known = {_contact_key(c.kind, c.value) for c in session.exec(select(Contact).where(Contact.organisation_id == org.id))}
    found = _contacts_for(org.id, cand, res.facts, _basis(camp), res.sources)
    session.add_all([c for c in found if _contact_key(c.kind, c.value) not in known])
    _save_features(session, org, profile, cand, res.facts, services)
    session.commit()  # release the write lock before the slow LLM call
    session.add(_compose(session, camp, org, profile, cand, res.facts, reading.text, services, quick))
    session.commit()


def _compose(
    session: Session,
    camp: Campaign,
    org: Organisation,
    profile: TargetProfile,
    cand: Candidate,
    facts: OrgFacts | None,
    text: str,
    services: Services,
    quick: bool,
) -> Message:
    """All versions of the message to one organisation. text: what its website says."""
    contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id)))
    channel, person = decide_channel(camp.mode, contacts), person_of(contacts) if camp.mode != "job_application" else ""
    if occasion := cand.raw.get("occasion"):
        channel = "form" if occasion["kind"] == "call" else channel

    chunks = []
    if profile.use_documents:
        chunks = retrieve(session, f"{profile.as_text()} {org_text(cand, facts)}", services.embedder, k=4)
    try:
        me = sender_of(session, camp, services.sender_name)
        own = {"text": text, "documents": _documents(session, profile, me), "reach": me.below, "person": person}
        own |= {"proof": me.proof(profile.offer_summary)} if isinstance(me, Firm) else {}
        session.rollback()  # no open transaction during the slow calls
        d = write_message(profile, cand, facts, chunks, services.llm, me.name, **own, quick=quick)
        return Message(
            organisation_id=org.id,
            channel=channel,
            subject=d.subject,
            body=d.body,
            call_script=d.call_script,
            form_text=d.form_text,
            linkedin_text=d.linkedin_text,
        )
    except Exception as e:
        return Message(organisation_id=org.id, channel=channel, status="failed", block_reason=f"Nachricht konnte nicht geschrieben werden: {e}")


def _documents(session: Session, profile: TargetProfile, me: Me) -> str:
    """The user's documents. They are private, so a company that is written for never speaks from them."""
    if isinstance(me, Firm) or not profile.use_documents:
        return ""
    return "\n\n".join(d.text for d in session.exec(select(Document)))


@behind()
def look_again(session: Session, campaign_id: int, services: Services) -> int:
    """After the quick search: companies whose website was not found within a few seconds get a second look without haste."""
    camp = session.get(Campaign, campaign_id)
    if not services.quick or camp is None or camp.status != "ready" or camp.mode == "audience" or not camp.profile_json:
        return 0
    profile = TargetProfile.model_validate_json(camp.profile_json)
    orgs = session.exec(select(Organisation).where(Organisation.campaign_id == campaign_id, Organisation.website == "")).all()
    cands = [(o.id, _candidate(session, o)) for o in orgs if '"occasion"' in o.raw_json]
    session.rollback()  # no open transaction while the websites are read

    def work(item: tuple[int, Candidate]) -> tuple[int, Candidate, Reading | None]:
        try:
            return *item, _read(item[1], profile, services, ask_model=False)
        except Exception as e:
            log.warning("second look failed: %s", e)
            return *item, None

    found = 0
    with ThreadPoolExecutor(max_workers=READERS) as pool:
        for org_id, cand, reading in pool.map(work, [c for c in cands if c[1].raw["occasion"]["kind"] != "call"]):
            org = session.get(Organisation, org_id)
            if not org or not cand.website or not reading or not reading.pages:
                continue
            org.website, org.domain, org.name = cand.website, registrable_domain(cand.website), cand.name
            org.raw_json = json.dumps(cand.raw, ensure_ascii=False, default=str)
            known = {_contact_key(c.kind, c.value) for c in session.exec(select(Contact).where(Contact.organisation_id == org_id))}
            place = ("", "") if any(kind == "address" for kind, _ in known) else _address(cand, reading.text, {})
            pages = [p.url for p in reading.pages]
            new = _contacts_for(org_id, cand, _first_contacts(reading, camp), _basis(camp), pages, place, *_people(reading, camp))
            session.add_all([c for c in new if _contact_key(c.kind, c.value) not in known])
            fit = session.exec(select(FitResult).where(FitResult.organisation_id == org_id)).first()
            if fit:
                judged = check_fit(profile, cand, reading.text, None)
                about = next((p.about for p in reading.pages if p.about), "")
                judged.reason = judged.reason or (f"Über sich selbst: „{about.rstrip(' .')}“" if about else "")
                fit.data_json = judged.model_dump_json()
                session.add(fit)
            row = session.exec(select(Research).where(Research.organisation_id == org_id)).first()
            if row:
                row.status, row.reason, row.sources_json = "ok", "", json.dumps(pages)
                session.add(row)
            msg = session.exec(select(Message).where(Message.organisation_id == org_id)).first()
            person = person_of([c for c in new if c.kind == "person"])
            if msg and msg.status == "draft" and person and msg.body.startswith("Guten Tag,"):
                msg.body, msg.form_text = (x.replace("Guten Tag,", hello(person), 1) for x in (msg.body, msg.form_text))
                session.add(msg)
            session.add(org)
            session.commit()
            found += 1
    if found:
        rescore_campaign(session, campaign_id)
        _log(session, session.get(Campaign, campaign_id), f"Zweiter Blick: {found} weitere Websites gefunden", None)
    return found


@behind()
def polish(session: Session, campaign_id: int, services: Services) -> int:
    """After the quick search: the language model writes its version of the first messages. Whatever the user touched meanwhile stays."""
    camp = session.get(Campaign, campaign_id)
    if not services.quick or camp is None or camp.status != "ready" or camp.mode == "audience" or not camp.profile_json:
        return 0
    profile = TargetProfile.model_validate_json(camp.profile_json)
    if profile.thorough:
        return 0
    rows = session.exec(
        select(Message, Organisation, Score)
        .join(Organisation, Organisation.id == Message.organisation_id)
        .join(Score, Score.organisation_id == Organisation.id)
        .where(Organisation.campaign_id == campaign_id, Message.status == "draft")
        .order_by(Score.value.desc())
    ).all()
    todo = [(m.id, m.body, o.id) for m, o, _ in rows if _still_quick(session, o.id)][: profile.max_drafts]
    if not todo:
        return 0
    if _saving(services):
        _log(session, camp, SAVING, None)
        return 0
    if camp.sender_id:  # the letters of a company are complete, see write_message
        _log(session, camp, f"Ergebnisse stehen. Die KI liest noch {len(todo)} Websites genauer", None)
    else:
        _log(session, camp, f"Ergebnisse stehen. Die KI feilt noch an {len(todo)} Texten", None)
    done = 0
    for message_id, before, org_id in todo:
        services.free.wait(timeout=600)  # somebody describes a new goal: that comes first
        if _saving(services):  # unplugged in the meantime
            break
        try:
            org = session.get(Organisation, org_id)
            cand = _candidate(session, org)
            reading = _read(cand, profile, services, ask_model=False)
            facts = extract_facts(cand, profile, reading, services.llm)
            row = session.exec(select(Research).where(Research.organisation_id == org_id)).first()
            if row:
                row.facts_json = facts.facts.model_dump_json() if facts.facts else "{}"
                session.add(row)
                session.commit()
            chunks = retrieve(session, f"{profile.as_text()} {org_text(cand, facts.facts)}", services.embedder, k=4) if profile.use_documents else []
            me = sender_of(session, session.get(Campaign, campaign_id), services.sender_name)
            people = list(session.exec(select(Contact).where(Contact.organisation_id == org_id))) if camp.mode != "job_application" else []
            own = {"text": reading.text, "documents": _documents(session, profile, me), "reach": me.below, "person": person_of(people)}
            own |= {"proof": me.proof(profile.offer_summary)} if isinstance(me, Firm) else {}
            session.rollback()
            d = write_message(profile, cand, facts.facts, chunks, services.llm, me.name, **own)
            msg = session.get(Message, message_id, populate_existing=True)
            if msg and msg.status == "draft" and msg.body == before:
                msg.subject, msg.body, msg.form_text, msg.linkedin_text = d.subject, d.body, d.form_text, d.linkedin_text
                session.add(msg)
                session.commit()
                done += 1
        except Exception as e:  # the first version is complete, it simply stays
            session.rollback()
            log.warning("text not improved: %s", e)
    camp = session.get(Campaign, campaign_id, populate_existing=True)
    if camp and camp.status == "ready":
        _log(session, camp, "Die KI ist fertig", None)
    return done


SAVING = (
    "Der Laptop läuft auf Akku, deshalb feilt die KI nicht an den Texten. Sie sind vollständig. Mit Netzteil holt sie es bei der nächsten Suche nach"
)


def _saving(services: Services) -> bool:
    """Better wording is not worth an empty battery: the local model takes one from 95 % to nothing in less than half an hour."""
    return bool(getattr(services.llm, "free", False)) and on_battery()


def _still_quick(session: Session, org_id: int) -> bool:
    row = session.exec(select(Research).where(Research.organisation_id == org_id)).first()
    return bool(row and json.loads(row.facts_json).get("quick"))


def _candidate(session: Session, org: Organisation) -> Candidate:
    contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id)))
    first = {k: next((c for c in contacts if c.kind == k), None) for k in ("email", "phone")}
    return Candidate(
        name=org.name,
        city=org.city,
        website=org.website or None,
        title=org.title or None,
        email=first["email"].value if first["email"] else None,
        phone=first["phone"].value if first["phone"] else None,
        source=org.source,
        source_url=org.source_url,
        raw=json.loads(org.raw_json),
    )


def write_up(session: Session, org_id: int, services: Services) -> None:
    """On request: message for an organisation that was found but not written to, e.g. because it was a weak match."""
    org = session.get(Organisation, org_id)
    if session.exec(select(Message).where(Message.organisation_id == org_id)).first():
        return
    camp = session.get(Campaign, org.campaign_id)
    profile = TargetProfile.model_validate_json(camp.profile_json)
    cand = _candidate(session, org)
    _write_up(session, camp, org, profile, cand, _read(cand, profile, services), services)
    rescore_campaign(session, camp.id)


def _blend(base: float, reasons: list[str], fit_json: str | None, occasion: bool = False, on_map: bool = False) -> tuple[float, list[str]]:
    """occasion, on_map: a public fact or the kind of place on the map proves the match, so how similar its name and website sound to the request
    hardly matters. Otherwise "Shisha Lounge" 40 km away would stand in front of the shisha bar around the corner."""
    if fit_json is None:  # searched with an older version
        return base, reasons
    if not fit_json:
        return min(base, 0.4), ["Nicht überprüfbar: kein lesbarer Text gefunden", *reasons]
    fit = Fit.model_validate_json(fit_json)
    if fit.rejected:
        return min(fit.value, 0.25), [fit.reason, *reasons]
    share = 0.08 if occasion or on_map else 0.25
    value = min(share * base + (1 - share) * fit.value + fit.bonus, 1.0)
    if any(c["verdict"] == "unknown" for c in fit.criteria):
        value *= UNPROVEN
    return value, [r for r in [fit.reason] if r] + reasons


def _org_rows(session: Session, campaign_id: int):
    stmt = select(Organisation, Score).join(Score, Score.organisation_id == Organisation.id).where(Organisation.campaign_id == campaign_id)
    return session.exec(stmt).all()


def rescore_campaign(session: Session, campaign_id: int) -> bool:
    rows = _org_rows(session, campaign_id)
    if not rows:
        return False
    X = {org.id: np.array(json.loads(score.features_json), dtype=np.float32) for org, score in rows}
    fb = session.exec(select(Feedback).where(Feedback.organisation_id.in_(list(X)))).all()
    labels = {f.organisation_id: f.label for f in fb}  # last feedback wins
    applying = session.get(Campaign, campaign_id).mode == "job_application"
    ranker = Ranker()
    fitted = False
    if labels:
        ids = list(labels)
        fitted = ranker.fit(np.array([X[i] for i in ids]), np.array([labels[i] for i in ids]))
    for org, score in rows:
        value, reasons = ranker.score(X[org.id])
        if not applying:  # that a restaurant looks for staff matters to applicants only
            reasons = [r for r in reasons if r != "Sucht aktuell Personal"]
        fit = session.exec(select(FitResult).where(FitResult.organisation_id == org.id)).first()
        on_map = org.source == "openstreetmap" and not fitted  # thumbs up and down say more than the map
        if shops := re.search(r'"_branches": (\d+)', org.raw_json):
            reasons = [f"{shops[1]} Standorte in der Nähe", *reasons]
        value, reasons = _blend(value, reasons, fit.data_json if fit else None, '"occasion"' in org.raw_json, on_map)
        score.value, score.reasons_json = value, json.dumps(reasons, ensure_ascii=False)
        session.add(score)
    session.commit()
    return fitted


def best_email(mode: str, contacts: list[Contact]) -> Contact | None:
    emails = [c for c in contacts if c.kind == "email"]
    allowed = ALLOWED_EMAIL_BASIS.get(mode)
    if allowed:
        emails.sort(key=lambda c: c.legal_basis not in allowed)
    return emails[0] if emails else None


def send_campaign(session: Session, campaign_id: int, services: Services) -> dict:
    camp = session.get(Campaign, campaign_id)
    attachments = [Path(d.path) for d in session.exec(select(Document).where(Document.attach)) if d.path and Path(d.path).exists()]
    result = {"sent": 0, "blocked": 0, "skipped": 0, "failed": 0}
    for org, _ in _org_rows(session, campaign_id):
        msg = session.exec(select(Message).where(Message.organisation_id == org.id)).first()
        if msg is None or msg.status in ("sent", "failed"):
            continue
        contacts = list(session.exec(select(Contact).where(Contact.organisation_id == org.id)))
        contact = best_email(camp.mode, contacts)
        ok, reason = check_send(camp.mode, msg, contact, camp.batch_approved)
        if not ok:
            if reason == "Nicht freigegeben" or msg.channel != "email":
                result["skipped"] += 1
                continue
            msg.status, msg.block_reason = "blocked", reason or ""
            result["blocked"] += 1
        elif services.email_channel is None:
            msg.block_reason = "E-Mail-Versand ist nicht eingerichtet (SMTP in den Einstellungen)."
            result["skipped"] += 1
        else:
            try:
                services.email_channel.send(contact.value, msg.subject, msg.body, attachments if camp.mode == "job_application" else [])
                msg.status, msg.sent_at, msg.block_reason = "sent", datetime.now(UTC), ""
                note(session, org.id, "sent", "E-Mail gesendet")
                set_state(session, org, "contacted")
                result["sent"] += 1
            except Exception as e:
                msg.status, msg.block_reason = "failed", f"Versand fehlgeschlagen: {e}"
                result["failed"] += 1
        session.add(msg)
        session.commit()  # persist each result at once: a later error must never cause a second send
    return result
