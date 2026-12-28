"""What the user already has elsewhere: accounts on other sites, and the people they know on LinkedIn.

No password is ever asked for and nothing is read on those sites. The accounts are ticks on the settings page: the sites the user can open at once
come first in every search. The contacts come from the file that LinkedIn hands out to everybody about themselves. It stays on this computer,
and the email addresses in it are not kept, because knowing somebody is no consent to advertising."""

import csv
import io
import json
import re
import zipfile
from collections import defaultdict
from datetime import date

from pydantic import BaseModel
from sqlmodel import Session, delete, func, select

from reachpilot.dedupe import slug
from reachpilot.models import Known, Setting
from reachpilot.web.site import registrable_domain
from reachpilot.where import Site, table

MAX_FILE = 20 * 1024 * 1024  # unpacked: thirty thousand contacts, the most LinkedIn allows, take about five
COLUMNS = {
    "first": ("first name", "vorname"),
    "last": ("last name", "nachname"),
    "url": ("url", "profil-url", "profile url"),
    "company": ("company", "unternehmen", "firma"),
    "position": ("position",),
    "connected": ("connected on", "verbunden am", "vernetzt am"),
}


class Account(BaseModel):
    """One account may open several entries of where.txt: LinkedIn finds people, companies and jobs."""

    id: str  # the domain
    name: str


def _short(name: str) -> str:
    return re.sub(r":.*|-(?:Gruppen|Server)$", "", name)


def site_name(url: str) -> str:
    """How the site behind a link is called. An unknown one keeps its domain."""
    domain = registrable_domain(url)
    names = {_short(s.name) for s in table().sites.values() if registrable_domain(s.url) == domain}
    return names.pop() if len(names) == 1 else domain


def possible() -> list[Account]:
    """Every site where an account makes a difference, by name."""
    found: dict[str, Account] = {}
    for site in table().sites.values():
        if site.account != "no":
            domain = registrable_domain(site.url)
            found.setdefault(domain, Account(id=domain, name=_short(site.name)))
    return sorted(found.values(), key=lambda a: a.name.lower())


LOGIN = {
    "linkedin.com": "https://www.linkedin.com/login",
    "meetup.com": "https://www.meetup.com/login/",
    "xing.com": "https://login.xing.com/",
    "facebook.com": "https://www.facebook.com/login",
}


def login_page(domain: str) -> str:
    """Where to log in with that site itself. Their passwords never pass through here."""
    return LOGIN.get(domain, f"https://www.{domain}/")


def google_key(session: Session) -> str:
    """The key somebody has made in a Google account of their own, for Street View inside the app."""
    row = session.get(Setting, "google")
    return row.value if row else ""


def save_google_key(session: Session, key: str) -> None:
    row = session.get(Setting, "google") or Setting(key="google")
    row.value = key
    session.add(row)
    session.commit()


def load_mine(session: Session) -> set[str]:
    row = session.get(Setting, "accounts")
    return set(json.loads(row.value)) if row and row.value else set()


def save_mine(session: Session, domains: list[str]) -> None:
    known = {a.id for a in possible()}
    row = session.get(Setting, "accounts") or Setting(key="accounts")
    row.value = json.dumps(sorted(known & set(domains)))
    session.add(row)
    session.commit()


def is_mine(site: Site, mine: set[str]) -> bool:
    return site.account != "no" and registrable_domain(site.url) in mine


def _text(data: bytes) -> str:
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                inside = next((i for i in z.infolist() if i.filename.rsplit("/", 1)[-1].lower() in ("connections.csv", "kontakte.csv")), None)
                if inside is None:
                    raise ValueError("In der ZIP-Datei fehlt Connections.csv. Wähle beim Export von LinkedIn „Kontakte“ aus.")
                if inside.file_size > MAX_FILE:
                    raise ValueError("Die Datei ist zu groß.")
                data = z.read(inside)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:  # broken, or locked with a password
            raise ValueError("Diese ZIP-Datei lässt sich nicht öffnen.") from e
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # saved once more with an older Excel


def read_contacts(data: bytes) -> list[Known]:
    """Connections.csv from LinkedIn, alone or inside the ZIP. A few lines of notes stand above the header."""
    lines = _text(data).splitlines(keepends=True)
    for start, line in enumerate(lines[:40], 1):
        cut = max(",;\t", key=line.count)
        head = [x.strip().lower() for x in next(csv.reader([line], delimiter=cut), [])]
        at = {key: next((head.index(n) for n in names if n in head), None) for key, names in COLUMNS.items()}
        if at["company"] is not None and (at["first"] is not None or at["last"] is not None):
            rest = lines[start:]
            break
    else:
        raise ValueError("Das ist nicht die Kontaktliste von LinkedIn. Sie heißt Connections.csv und hat eine Spalte „Company“.")
    out: dict[str, Known] = {}
    for row in csv.reader(rest, delimiter=cut):

        def cell(key: str, row: list[str] = row) -> str:
            i = at[key]
            return " ".join(row[i].split())[:200] if i is not None and i < len(row) else ""

        name, company = f"{cell('first')} {cell('last')}".strip(), cell("company")
        url = cell("url") if re.match(r"https://(?:[a-z]+\.)?linkedin\.com/", cell("url")) else ""
        if name:  # who has closed their profile appears without a name
            out[url or f"{name}|{company}"] = Known(
                name=name, company=company, company_key=slug(company), position=cell("position"), url=url, connected=cell("connected")
            )
    if not out:
        raise ValueError("In dieser Datei steht kein einziger Kontakt.")
    return list(out.values())


def save_contacts(session: Session, contacts: list[Known], today: date | None = None) -> int:
    """The new file replaces the old one: who is no longer a contact disappears here too."""
    session.exec(delete(Known))
    session.add_all(contacts)
    row = session.get(Setting, "known") or Setting(key="known")
    row.value = (today or date.today()).isoformat()
    session.add(row)
    session.commit()
    return len(contacts)


def forget_contacts(session: Session) -> None:
    session.exec(delete(Known))
    if row := session.get(Setting, "known"):
        session.delete(row)
    session.commit()


def contacts_state(session: Session) -> dict:
    row = session.get(Setting, "known")
    return {"many": session.exec(select(func.count()).select_from(Known)).one(), "since": row.value if row else ""}


def _keys(name: str, city: str) -> set[str]:
    """'Siemens AG Bad Homburg' on the map is 'Siemens' in a profile."""
    key, town = slug(name), slug(city)
    short = key.removesuffix(f"-{town}") if town else key
    return {key, short} - {""}


def known_at(session: Session, orgs: list[tuple[int, str, str]]) -> dict[int, list[dict]]:
    """orgs: id, name and town. Only the same company name counts: a wrong "you know somebody there" is worse than none."""
    keys = {org_id: _keys(name, city) for org_id, name, city in orgs}
    people: dict[str, list[Known]] = defaultdict(list)
    for k in session.exec(select(Known).where(Known.company_key != "").order_by(Known.name)) if keys else ():
        people[k.company_key].append(k)
    return {i: [k.model_dump(include={"name", "position", "url"}) for key in sorted(ks) for k in people.get(key, [])] for i, ks in keys.items()}
