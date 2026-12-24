"""Why a company may want to listen right now, in plain sentences.

Every occasion is a public fact from official open data: a contract won, a research project, a call for offers. It is quoted, never judged."""

import re
from datetime import date

from reachpilot.desk import MONTHS

_FILE_NUMBER = re.compile(r"(?:(?:Vergabe|Los|VE|LV|Az|Nr|Auftrag|Projekt)\.?\s*)?[\d./_\-]+", re.I)


def money(value: float) -> str:
    """611668.57 becomes '611.669 €'."""
    return f"{value:,.0f} €".replace(",", ".")


def on(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day}. {MONTHS[d.month - 1]} {d.year}"


def month(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{MONTHS[d.month - 1]} {d.year}"


def short(title: str, words: int = 14) -> str:
    """Titles of public contracts can run over three lines."""
    parts = re.split(r"\s+[-–]\s+", re.sub(r"^[\d./_\-]{4,}\s+(?=\w)", "", title.strip(" .„“\"")))
    parts = [p for p in parts if not _FILE_NUMBER.fullmatch(p)] or parts
    while len(parts) > 1 and len(" - ".join(parts).split()) > words:  # who builds what: the client comes first, the work last
        parts.pop(0)
    all_ = " - ".join(parts).split()
    return " ".join(all_[:words]) + (" …" if len(all_) > words else "")


def lines(o: dict) -> tuple[str, str, str]:
    """What happened, what it is about, and the small print, to be read at a glance in a list."""
    title = short(o["title"])
    if o["kind"] == "award":
        worth = f" über {money(o['value'])}" if o.get("value") else ""
        more = f", {o['count']} Aufträge seit {month(o['since'])}" if o.get("count", 1) > 1 else ""
        return f"Öffentlicher Auftrag{worth}", title, f"gemeldet am {on(o['day'])}{more}"
    if o["kind"] == "research":
        when = f"EU-Forschungsprojekt {'beendet im' if _over(o) else 'bis'} {month(o['end'])}"
        return when, f"{o['acronym']}: {title}" if o.get("acronym") else title, "leitet das Projekt" if o.get("role") == "coordinator" else ""
    return (f"Angebote bis {on(o['until'])}" if o.get("until") else "Angebote gesucht"), title, ""


def headline(o: dict) -> str:
    """The same in one line."""
    what, title, more = lines(o)
    return f"{what}: „{title}“{', ' + more if more else ''}"


def opener(o: dict, we: bool) -> str:
    """First sentence of a letter: says where the sender knows it from. It follows a greeting with a comma."""
    title, seen = short(o["title"], 12), "haben wir gelesen" if we else "habe ich gelesen"
    why = "Deshalb schreiben wir Ihnen." if we else "Deshalb schreibe ich Ihnen."
    if o["kind"] == "award":
        whom = f" (Auftraggeber: {o['buyer']})" if o.get("buyer") and len(o["buyer"]) <= 60 else ""
        return f"in den öffentlichen Bekanntmachungen {seen}, dass Sie den Auftrag „{title}“ gewonnen haben{whom}. Herzlichen Glückwunsch dazu."
    if o["kind"] == "research":
        name = o.get("acronym") or title
        doing = "beteiligt waren" if _over(o) else "arbeiten"
        return f"in der EU-Datenbank CORDIS {seen}, dass Sie am Forschungsprojekt {name} {doing}. {why}"
    return f"auf dem Bekanntmachungsservice des Bundes {seen}, dass Sie Angebote für „{title}“ suchen."


def headed(o: dict) -> str:
    """Subject of a letter: about them, not about the offer."""
    if o["kind"] == "award":
        return f"Ihr öffentlicher Auftrag „{short(o['title'], 9)}“"
    if o["kind"] == "research":
        return f"Ihr Forschungsprojekt {o.get('acronym') or short(o['title'], 9)}"
    return f"Ihre Ausschreibung „{short(o['title'], 9)}“"


def spoken(o: dict) -> str:
    """The same reason on the phone, in one breath."""
    if o["kind"] == "award":
        return f"Ich habe gelesen, dass Sie den Auftrag „{short(o['title'], 8)}“ gewonnen haben, Glückwunsch."
    if o["kind"] == "research":
        return f"Ich habe von Ihrem Forschungsprojekt {o.get('acronym') or short(o['title'], 6)} gelesen."
    return f"Es geht um Ihre Ausschreibung „{short(o['title'], 8)}“."


def greeting(o: dict) -> str:
    """The reason for a contact request on LinkedIn, without a word of advertising. Such a request holds 200 characters."""
    if o["kind"] == "award":
        return f"Glückwunsch zum Auftrag „{short(o['title'], 6)}“."
    if o["kind"] == "research":
        return f"Ihr Forschungsprojekt {o.get('acronym') or short(o['title'], 5)} finde ich spannend."
    return f"ich habe Ihre Ausschreibung „{short(o['title'], 6)}“ gesehen."


def _over(o: dict) -> bool:
    return o["end"] < date.today().isoformat()
