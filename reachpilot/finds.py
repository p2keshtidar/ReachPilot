"""Somebody the user found themselves on another site: a profile, an ad, a group. A link and a name are enough.

From then on the find is kept like any other match, with a first message, a state and a reminder. It never goes to a language model or into a
report for customers, no search changes it, and it can be deleted with one click, because it is often a private person."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlmodel import Session, select

from reachpilot.accounts import site_name
from reachpilot.again import ABOUT_A_MATCH
from reachpilot.concepts import get
from reachpilot.desk import note, set_due
from reachpilot.me import Me
from reachpilot.models import Campaign, Message, Organisation
from reachpilot.path import invitation
from reachpilot.people import with_titles
from reachpilot.profile import TargetProfile
from reachpilot.where import first_words

SOURCE = "find"
FALLBACK = {
    "job_application": "Guten Tag [Name],\nIhre Stelle [Stelle] hat mich angesprochen, weil [Grund]. Ich bin [Beruf] und bringe [zwei Stärken] mit. "
    "Ist die Stelle noch frei, und an wen darf ich meine Unterlagen schicken?\nViele Grüße\n[dein Name]",
    "inquiry": "Guten Tag [Name],\nich habe Sie auf {site} gefunden und suche [was du suchst] in [Ort]. Haben Sie [Zeitraum] Zeit, "
    "und was würde das kosten?\nViele Grüße\n[dein Name]",
}


def tidy_link(url: str) -> str:
    """Without what only serves counting clicks, so that the same profile is recognised again."""
    url = url.strip()
    parts = urlsplit(url if re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) else f"https://{url}")
    if parts.scheme.lower() not in ("http", "https") or "." not in (parts.hostname or "") or re.search(r"\s", url):
        raise ValueError("Das ist kein Link. Kopiere die ganze Adresse aus der Zeile oben im Browser.")
    query = [] if parts.hostname.endswith("linkedin.com") else [(k, v) for k, v in parse_qsl(parts.query) if not re.match(r"utm_|fbclid|gclid", k)]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), ""))


def _greeted(text: str, name: str) -> str:
    """The name goes where the gap was. Without one the greeting stays whole."""
    if not name:
        return re.sub(r" \[Name\](?=,)", "", text)
    return text.replace("[Name]", with_titles(name))


def first_message(camp: Campaign, me: Me, site: str, name: str, firm: str) -> str:
    """What the goal suggests, filled in with what is known. What is still in brackets only the user knows."""
    if camp.mode == "sales" and site in ("LinkedIn", "XING"):  # there a contact request comes first, short and without an offer
        return invitation(firm or "Ihr Profil", name, None, me, get(camp.concept, camp.mode))
    profile = TargetProfile.model_validate_json(camp.profile_json) if camp.profile_json else TargetProfile(mode=camp.mode, offer_summary="")
    text = first_words(profile) or FALLBACK.get(camp.mode, FALLBACK["inquiry"]).replace("{site}", site)
    known = {"[Firma]": firm, "[dein Name]": me.name, "[dein Vorname]": me.name.split(" ")[0], "[Ort]": (profile.regions or [""])[0]}
    for gap, value in known.items():
        text = text.replace(gap, value) if value else text
    return _greeted(text, name)


def add_find(session: Session, camp: Campaign, me: Me, url: str, name: str, firm: str = "", said: str = "", due: str = "") -> Organisation:
    """Raises ValueError if the link is none, and LookupError with the id if it is already there."""
    link, name, firm = tidy_link(url), " ".join(name.split()), " ".join(firm.split())
    key = f"{SOURCE}:{link}"  # never a name: a search may still find the company behind it
    if old := session.exec(select(Organisation.id).where(Organisation.campaign_id == camp.id, Organisation.dedupe_key == key)).first():
        raise LookupError(old)
    site = site_name(link)
    org = Organisation(
        campaign_id=camp.id,
        name=name or firm or site,
        title=firm if name else "",
        source=SOURCE,
        source_url=link,
        raw_json=json.dumps({"site": site}, ensure_ascii=False),
        dedupe_key=key,
        name_key=key,
    )
    session.add(org)
    session.flush()
    session.add(Message(organisation_id=org.id, channel="direct", body=first_message(camp, me, site, name, firm)))
    note(session, org.id, "found", f"Eingetragen von {site}")
    if said.strip():
        note(session, org.id, "note", said)
    set_due(session, org.id, due)
    session.commit()
    session.refresh(org)
    return org


def forget(session: Session, org: Organisation) -> None:
    """Removes a find with everything about it."""
    for table in ABOUT_A_MATCH:
        for row in session.exec(select(table).where(table.organisation_id == org.id)):
            session.delete(row)
    session.delete(org)
    session.commit()
