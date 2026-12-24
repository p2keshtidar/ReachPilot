"""Campaign run: profile -> sources -> dedupe -> research -> score -> drafts. And sending."""

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from reachpilot.addresses import find_address, from_tags
from reachpilot.agent.fit import Fit, check_fit, is_excluded
from reachpilot.agent.research import OrgFacts, Reading, ResearchResult, contacts_in, extract_facts, read_pages
from reachpilot.agent.skim import skim
from reachpilot.agent.triage import sort_titles, suggest_terms
from reachpilot.concepts import get
from reachpilot.dedupe import SHARED_DOMAINS, all_keys, dedupe_key, merge_candidates, name_key, registrable_domain
from reachpilot.desk import blocked_keys, note, set_state
from reachpilot.embed import Embedder
from reachpilot.live import CHOSEN, FITS, NAMES, OUT, READ, Board
from reachpilot.me import load_me
from reachpilot.models import Campaign, Contact, Document, Feedback, FitResult, Message, Organisation, Research, Score
from reachpilot.power import HINT, on_battery
from reachpilot.profile import TargetProfile, build_profile
from reachpilot.quick import PAGES, READ_SECONDS, SKIM_SECONDS, Hurry, Places, read_each, sort_by_words
from reachpilot.rag import retrieve
from reachpilot.ranking import Ranker, features, org_text, prefilter_score
from reachpilot.send.policy import ALLOWED_EMAIL_BASIS, check_send, decide_channel
from reachpilot.services import Services
from reachpilot.sources.base import Candidate
from reachpilot.sources.csv_import import CSVSource
from reachpilot.writer import write_message

log = logging.getLogger(__name__)
UNPROVEN = 0.7  # a must-have nobody could confirm ranks behind matches where it is proven
WORTH_WRITING = 0.45  # fit value from which facts and a message are prepared right away
ORDER = {"exact": 0, "related": 1, "different": 2}
MAX_TITLES = 60  # titles the model reads per search, about 8 seconds per 10
READERS = 6  # websites read at the same time
POOL = 400  # candidates taken from each source before the shortlist


def _log(session: Session, camp: Campaign, line: str, progress: Callable[[str], None] | None) -> None:
    camp.progress = (camp.progress + "\n" + line).strip()[-4000:]
    session.add(camp)
    session.commit()
    if progress:
        progress(line)


def _sources_for(camp: Campaign, profile: TargetProfile, services: Services) -> list:
    if camp.mode == "job_application" and not profile.from_map:
        names = ["arbeitsagentur"]
    else:
        names = ["openstreetmap"] if profile.regions or not camp.csv_text else []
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
    locate = getattr(sources.get(cand.source), "locate", None)
    on_map = locate(cand) if locate else ""
    found = find_address(text, on_map, cand.city)
    return found, cand.source_url if found == on_map else cand.website or cand.source_url


def _first_contacts(reading: Reading, camp: Campaign) -> OrgFacts:
    """Every match gets its contacts at once, also those nobody writes to yet."""
    found = contacts_in(reading, camp.mode == "job_application")
    return OrgFacts(summary="", emails=found.emails, phones=found.phones, contact_form_url=found.form)


def _own_emails(emails: list[str], website: str | None) -> list[str]:
    """An imprint often names the web agency too. If the organisation has an address at its own domain, only that one counts."""
    home = registrable_domain(website) if website else ""
    own = [e for e in emails if home and registrable_domain(e.split("@")[-1]) == home]
    return own or emails


def _contacts_for(
    org_id: int, cand: Candidate, facts: OrgFacts | None, basis: str | None, sources: list[str], place: tuple[str, str] = ("", "")
) -> list[Contact]:
    """sources: the pages read. place: postal address and where it was found."""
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
    if facts:
        site = sources[0] if sources else cand.source_url
        for e in _own_emails(facts.emails, cand.website):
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


class _Abort(Exception):
    pass


def _run(session: Session, camp: Campaign, services: Services, limit: int | None, progress) -> None:
    try:
        if camp.profile_json:
            profile = TargetProfile.model_validate_json(camp.profile_json)
        else:
            profile = build_profile(camp.description, camp.mode, services.llm)
            camp.profile_json = profile.model_dump_json()
        _log(session, camp, f"Zielprofil: {profile.offer_summary}", progress)
    except Exception as e:
        raise _Abort(f"Zielprofil fehlgeschlagen: {e}") from e

    limit = limit or profile.max_results
    fast = services.quick and not profile.thorough
    board = services.live.start(camp.id)
    matcher = Hurry(services.matcher, 2.5) if fast and services.matcher else None
    cands: list[Candidate] = []
    for src in _sources_for(camp, profile, services):
        try:
            find = getattr(src, "search_quick", src.search) if fast else src.search
            found = find(profile, POOL)
            _log(session, camp, f"{src.name}: {len(found)} Treffer", progress)
            if found and found[0].raw.get("_partial"):
                _log(session, camp, "Die Karte antwortet gerade langsam. Das ist eine Auswahl, eine spätere Suche findet mehr", progress)
            cands += found
        except Exception as e:  # one failing source must not stop the run
            _log(session, camp, f"{src.name}: Fehler ({type(e).__name__}: {e})", progress)

    board.found(cands, (profile.regions or [""])[0], profile.radius_km)
    existing = blocked_keys(session)  # whoever objected once never comes up again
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
        else:
            cands = _sort_and_extend(session, camp, profile, cands, services, limit, progress)
    # best first, so that merging keeps the best posting of each employer and the limit cuts the weakest
    kept = [c for c in cands if not is_excluded(profile, c)]
    if len(kept) < len(cands):
        _log(session, camp, f"{len(cands) - len(kept)} Treffer durch deine Ausschlüsse entfernt", progress)
    cands = kept
    pool = [c for c in shortlist(cands, profile, services) if not (all_keys(c) & existing)]
    if len(pool) > limit and any(c.source == "openstreetmap" for c in pool):
        _log(session, camp, "Ich überfliege die Startseiten und suche nach dem, was dir wichtig ist", progress)
        pool, read, good = skim(
            pool,
            profile,
            services.fetcher,
            **({"seconds": SKIM_SECONDS} if fast else {}),
            seen=lambda c, good: board.mark(c, NAMES if good else READ),
        )
        if read:
            _log(session, camp, f"{read} Startseiten überflogen, {good} davon nennen, was du brauchst", progress)
    new = pool[:limit]
    for cand in new:
        board.mark(cand, CHOSEN)
    _log(session, camp, f"{len(new)} neue Organisationen", progress)
    if len(pool) > len(new):
        _log(session, camp, f"Vorauswahl: die {len(new)} besten von {len(pool)} werden genau geprüft", progress)

    # first check everyone, so that the ranking is visible early; then write, best match first
    session.commit()
    to_write = []
    sources = services.sources
    if fast:
        places = Places(new, services.sources, READ_SECONDS)
        readings = read_each(new, lambda c, until: _read(c, profile, services, ask_model=False, until=until), services.fetcher)
        sources = {name: places for name in services.sources}
    else:
        readings = zip(new, _read_all(new, profile, services), strict=True)
    for cand, reading in readings:
        try:
            item = _check(session, camp, profile, cand, reading.result(), services, sources, fast, matcher)
            _show(session, camp, cand, board)
            if item:
                to_write.append(item)
            _log(session, camp, f"✓ {cand.name}", progress)
        except Exception as e:  # one organisation must not stop the run
            session.rollback()
            _log(session, camp, f"✗ {cand.name}: {type(e).__name__}: {e}", progress)
    rescore_campaign(session, camp.id)

    to_write = sorted(to_write, key=lambda x: -x[0])[: profile.max_drafts]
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


def shortlist(cands: list[Candidate], profile: TargetProfile, services: Services) -> list[Candidate]:
    """Best first and every organisation once."""
    order = {
        id(c): (c.source != "csv", not c.raw.get("names"), ORDER.get(c.match, 1), -prefilter_score(profile, c, services.embedder)) for c in cands
    }
    return merge_candidates(sorted(cands, key=lambda c: order[id(c)]))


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
    if reading.text:
        try:
            fit = check_fit(profile, cand, reading.text, None if fast else services.llm, matcher)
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
        )
    )
    _save_features(session, org, profile, cand, None, services)
    session.commit()
    if fit and (fit.rejected or fit.value < WORTH_WRITING):
        return None
    unproven = fit is not None and any(c["verdict"] == "unknown" for c in fit.criteria)
    return (fit.value * (UNPROVEN if unproven else 1.0) if fit else 0.0), org, cand, reading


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


def _read(cand: Candidate, profile: TargetProfile, services: Services, ask_model: bool = True, until: float | None = None) -> Reading:
    enrich = getattr(services.sources.get(cand.source), "enrich", None)
    if enrich and not cand.description:
        try:
            enrich(cand)
        except Exception as e:  # the short version is still usable
            log.warning("no details for %s: %s", cand.source_url, e)
    return read_pages(cand, profile, services.fetcher, services.llm if ask_model else None, **({"max_pages": PAGES, "until": until} if until else {}))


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
    channel = decide_channel(camp.mode, list(session.exec(select(Contact).where(Contact.organisation_id == org.id))))

    chunks = []
    if profile.use_documents:
        chunks = retrieve(session, f"{profile.as_text()} {org_text(cand, res.facts)}", services.embedder, k=4)
    try:
        documents = "\n\n".join(d.text for d in session.exec(select(Document))) if profile.use_documents else ""
        me = load_me(session, services.sender_name)
        session.rollback()  # no open transaction during the slow calls
        d = write_message(
            profile, cand, res.facts, chunks, services.llm, me.name, text=reading.text, documents=documents, reach=me.reach, quick=quick
        )
        msg = Message(
            organisation_id=org.id,
            channel=channel,
            subject=d.subject,
            body=d.body,
            call_script=d.call_script,
            form_text=d.form_text,
            linkedin_text=d.linkedin_text,
        )
    except Exception as e:
        msg = Message(organisation_id=org.id, channel=channel, status="failed", block_reason=f"Nachricht konnte nicht geschrieben werden: {e}")
    session.add(msg)
    session.commit()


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
    todo = [(m.id, m.body, o.id) for m, o, _ in rows if _still_quick(session, o.id)]
    if not todo:
        return 0
    _log(session, camp, f"Ergebnisse stehen. Die KI feilt noch an {len(todo)} Texten", None)
    done = 0
    for message_id, before, org_id in todo:
        services.free.wait(timeout=600)  # somebody describes a new goal: that comes first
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
            documents = "\n\n".join(d.text for d in session.exec(select(Document))) if profile.use_documents else ""
            me = load_me(session, services.sender_name)
            session.rollback()
            d = write_message(profile, cand, facts.facts, chunks, services.llm, me.name, text=reading.text, documents=documents, reach=me.reach)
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
        _log(session, camp, "Alle Texte sind fertig", None)
    return done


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


def _blend(base: float, reasons: list[str], fit_json: str | None) -> tuple[float, list[str]]:
    if fit_json is None:  # searched with an older version
        return base, reasons
    if not fit_json:
        return min(base, 0.4), ["Nicht überprüfbar: kein lesbarer Text gefunden", *reasons]
    fit = Fit.model_validate_json(fit_json)
    if fit.rejected:
        return min(fit.value, 0.25), [fit.reason, *reasons]
    value = 0.25 * base + 0.75 * fit.value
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
        value, reasons = _blend(value, reasons, fit.data_json if fit else None)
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
