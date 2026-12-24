"""Reads a reply: what does it mean, which dates, prices and questions are in it, and how could the user answer?

A small model (replies.txt) recognises the kind of reply, rules find dates and prices, and the answers are hand-written.
So nothing in an answer is made up, and it is there at once."""

import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from reachpilot.desk import MONTHS, in_words
from reachpilot.embed import fold
from reachpilot.textmodel import TextModel, read_examples

KINDS = {
    "appointment": "Ein Termin wird vorgeschlagen",
    "question": "Es gibt Rückfragen",
    "offer": "Ein Angebot mit Preis",
    "interest": "Es besteht Interesse",
    "decline": "Eine Absage",
    "received": "Nur eine Eingangsbestätigung",
    "away": "Eine Abwesenheitsnotiz",
    "stop": "Keine weiteren Nachrichten erwünscht",
    "unclear": "Nicht eindeutig, bitte selbst lesen",
}
NEXT_STATE = {"interest": "won", "decline": "lost", "stop": "lost"}
WEEKDAYS = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
_SENTENCE = re.compile(r"(?<=[.!?])(?<!\d\.)\s+(?=[A-ZÄÖÜ„\"])|\n+")  # not after "14." in "14. Januar"
_QUOTED = re.compile(r"^\s*(>|Am .{5,80} schrieb|On .{5,80} wrote|Von: |From: |-{3,}|_{5,})")
_MONEY = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{2})?\s?(?:€|Euro|EUR)|\d+(?:,\d{2})?\s?(?:€|Euro\b|EUR\b)|€\s?\d+(?:[.,]\d+)*")
_DAY = re.compile(rf"\b(\d{{1,2}})\.\s?(?:(\d{{1,2}})\.(?:\s?(\d{{4}}|\d{{2}})\b)?|({'|'.join(MONTHS)})(?:\s+(\d{{4}}))?)", re.I)
_TIME = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(?:Uhr|h\b)|\b(\d{1,2}):(\d{2})\b")
_WEEKDAY = re.compile(r"\b(?:am |nächsten |kommenden )?(montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)", re.I)
_WANTS = (
    "Lebenslauf",
    "Zeugnis",
    "Arbeitsprobe",
    "Referenz",
    "Foto",
    "Nachweis",
    "Gehaltsvorstellung",
    "Eintrittstermin",
    "Führungszeugnis",
    "Portfolio",
    "Ausweis",
)


class Answer(BaseModel):
    title: str
    text: str


class Reply(BaseModel):
    kind: str
    label: str
    sure: bool
    dates: list[str] = Field(default_factory=list)  # ISO, with time if one was named
    date_words: list[str] = Field(default_factory=list)
    money: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    wants: list[str] = Field(default_factory=list)
    state: str = ""  # suggested new state
    due: str = ""  # suggested reminder
    answers: list[Answer] = Field(default_factory=list)


@lru_cache(maxsize=1)
def model() -> TextModel:
    return TextModel(read_examples(Path(__file__).parent / "replies.txt"))


def own_words(text: str) -> str:
    """Only the new part: quoted earlier messages below a reply are cut off."""
    out = []
    for line in text.replace("\r", "").splitlines():
        if _QUOTED.match(line):
            break
        out.append(line)
    return "\n".join(out).strip() or text.strip()


def find_dates(text: str, today: date) -> list[tuple[str, str]]:
    """(ISO date or date and time, the sentence it comes from), in the order of the text."""
    out: list[tuple[str, str]] = []
    for sentence in _SENTENCE.split(text):
        days: list[date] = []
        for m in _DAY.finditer(sentence):
            month = int(m[2]) if m[2] else [x.lower() for x in MONTHS].index(m[4].lower()) + 1
            year = int(m[3] or m[5] or 0)
            year = year + 2000 if 0 < year < 100 else year
            try:
                day = date(year or today.year, month, int(m[1]))
            except ValueError:
                continue
            days.append(day.replace(year=day.year + 1) if not year and day < today - timedelta(days=60) else day)
        if not days and (w := _WEEKDAY.search(sentence)):
            ahead = (WEEKDAYS.index(w[1].lower()) - today.weekday()) % 7 or 7
            days = [today + timedelta(days=ahead)]
        clock = _TIME.search(_DAY.sub(" ", sentence))
        for day in days[:3]:
            hour, minute = (int(clock[1] or clock[3]), int(clock[2] or clock[4] or 0)) if clock else (24, 0)
            stamp = f"{day.isoformat()}T{hour:02}:{minute:02}" if hour < 24 and minute < 60 else day.isoformat()
            if stamp not in [x for x, _ in out]:
                out.append((stamp, " ".join(sentence.split())))
    return out


def spoken(stamp: str) -> str:
    """'2027-01-14T15:00' becomes 'Donnerstag, 14. Januar, um 15 Uhr'."""
    at = datetime.fromisoformat(stamp)
    text = f"{WEEKDAYS[at.weekday()].capitalize()}, {in_words(at.date())}"
    return text + (f", um {at.hour}{f':{at.minute:02}' if at.minute else ''} Uhr" if "T" in stamp else "")


# greetings and thanks stand in every reply, also in a no
_HELLO = re.compile(r"^\s*(sehr geehrte|guten tag|hallo|liebe|moin)[^,!.]{0,60}[,!.]\s*", re.I)
_POLITE = re.compile(r"(mit freundlichen|viele|beste) grüße|(vielen |herzlichen |besten )?danke? (ihnen )?(sehr )?für [^,.!]*[.!]?$", re.I)
_SIGNS = (  # wording that settles it, on top of what the model says
    (r"nicht im buero|wieder im buero|(im|auf) urlaub|dienstreise|abwesend|betriebsferien|out of (the )?office", "away", 0.9),
    (r"\b(leider|bedauer\w*|unfortunately)\b[^.!?]*\b(nicht|kein\w*|absag\w*|ablehn\w*|ausgebucht|vergeben|cannot|not)\b", "decline", 0.5),
    (r"moechten? (jedoch |aber |gern )?wissen|benoetigen? (wir |ich )?(jedoch |aber )?(noch )?(ein|weitere)|koennten sie (uns|mir)", "question", 0.5),
    (r"(eingegangen|erhalten|angekommen)\b.*\b(pruefen|bearbeite\w*|melden|in verbindung|kontaktieren)|automatisch erstellt", "received", 0.4),
)


def kind_of(text: str, dates: list, money: list) -> tuple[str, bool]:
    """Most sentences of a reply are politeness: the clearest single sentence decides, some kinds beat others."""
    points = {k: -9.0 for k in KINDS if k != "unclear"}
    parts = [_HELLO.sub("", x).strip() for x in _SENTENCE.split(text)]
    said = [x for x in parts if len(x.split()) > 2 and not _POLITE.match(x)] or [text]
    for sentence in [" ".join(said), *said]:
        for label, value in model().rank(sentence):
            points[label] = max(points[label], value)
    if not money:
        points["offer"] -= 0.6
    if dates:
        points["appointment"] += 0.15
    low = fold(text)
    for pattern, label, plus in _SIGNS:
        if re.search(pattern, low):
            points[label] += plus
    if money and max(points, key=points.get) in ("question", "interest") and points["offer"] > -0.75:
        return "offer", False  # a price together with a question or a friendly word is an offer
    ranked = sorted(points.items(), key=lambda x: -x[1])
    if ranked[0][1] < -0.5:
        return "unclear", False
    clear = ranked[0][1] - ranked[1][1] > 0.25 or (ranked[0][0] == "appointment" and any("T" in d for d, _ in dates))
    return ranked[0][0], clear


def read_reply(text: str, mode: str, signature: str, we: bool = False, today: date | None = None) -> Reply:
    today = today or date.today()
    words = own_words(text)[:8000]
    dates, money = find_dates(words, today), list(dict.fromkeys(m.group(0) for m in _MONEY.finditer(words)))
    kind, sure = kind_of(words, dates, money)
    questions = [" ".join(x.split()) for x in _SENTENCE.split(words) if x.strip().endswith("?")][:5]
    low = fold(words)
    wants = [w for w in _WANTS if fold(w) in low] if kind in ("question", "received", "appointment") else []
    ahead = [d for d, _ in dates if d[:10] >= today.isoformat()]
    due = {"received": today + timedelta(days=10), "question": today + timedelta(days=1), "offer": today + timedelta(days=2)}.get(kind)
    if kind in ("appointment", "away") and ahead:
        due = date.fromisoformat((max if kind == "away" else min)(ahead)[:10]) + timedelta(days=1 if kind == "away" else 0)
    return Reply(
        kind=kind,
        label=KINDS[kind],
        sure=sure,
        dates=ahead[:3],
        date_words=[spoken(d) for d in ahead[:3]],
        money=money[:5],
        questions=questions,
        wants=wants,
        state=NEXT_STATE.get(kind, ""),
        due=due.isoformat() if due else "",
        answers=answers(kind, mode, signature, we, ahead, money, questions, wants),
    )


def answers(
    kind: str, mode: str, signature: str, we: bool, dates: list[str], money: list[str], questions: list[str], wants: list[str]
) -> list[Answer]:
    """Ready to edit. "…" marks what only the user knows."""
    job = mode == "job_application"

    def letter(title: str, me: str, us: str) -> Answer:
        return Answer(title=title, text=f"Guten Tag,\n\n{us if we else me}\n\nMit freundlichen Grüßen\n{signature}".strip())

    when = spoken(dates[0]) if dates else ""
    thanks = "vielen Dank für Ihre Nachricht."
    rest = [q for q in questions if not (_DAY.search(q) or _TIME.search(q) or _WEEKDAY.search(q))]  # asked besides the date
    more = "".join(f"\n\nZu Ihrer Frage „{q}“\n…" for q in rest)
    if kind == "appointment":
        fits = f"Der Termin am {when} passt" if when else "Ein Gespräch passt"
        cannot = f"Am {when} kann ich leider nicht." if when else "Dieser Termin passt mir leider nicht."
        we_cannot = f"Am {when} können wir leider nicht." if when else "Dieser Termin passt uns leider nicht."
        return [
            letter("Zusagen", f"{thanks} {fits} mir gut. Ich freue mich darauf.{more}", f"{thanks} {fits} uns gut. Wir freuen uns darauf.{more}"),
            letter(
                "Anderen Termin vorschlagen", f"{thanks} {cannot} Geht es bei Ihnen auch am …?", f"{thanks} {we_cannot} Geht es bei Ihnen auch am …?"
            ),
        ]
    if kind == "question":
        listed = "\n\n".join(f"„{q}“\n…" for q in questions) or "…"
        extra = f"\n\nIm Anhang finden Sie: {', '.join(wants)}." if wants else ""
        return [
            letter(
                "Fragen beantworten",
                f"{thanks} Gern beantworte ich Ihre Fragen:\n\n{listed}{extra}",
                f"{thanks} Gern beantworten wir Ihre Fragen:\n\n{listed}{extra}",
            )
        ]
    if kind == "offer":
        price = f" über {money[0]}" if money else ""
        offer = f"vielen Dank für Ihr Angebot{price}."
        until = "Bis wann gilt der Preis, und was ist darin enthalten?"
        return [
            letter(
                "Angebot annehmen",
                f"{offer} Ich nehme es gern an. Bitte schicken Sie mir eine Bestätigung mit Preis und Termin.{more}",
                f"{offer} Wir nehmen es gern an. Bitte schicken Sie uns eine Bestätigung mit Preis und Termin.{more}",
            ),
            letter(
                "Noch vergleichen",
                f"{offer} Ich vergleiche gerade noch und melde mich bis zum … bei Ihnen. {until}{more}",
                f"{offer} Wir vergleichen gerade noch und melden uns bis zum … bei Ihnen. {until}{more}",
            ),
            letter(
                "Absagen",
                f"{offer} Ich habe mich für eine andere Lösung entschieden. Danke für Ihre Mühe.",
                f"{offer} Wir haben uns für eine andere Lösung entschieden. Danke für Ihre Mühe.",
            ),
        ]
    if kind == "interest":
        ask = "Wann passt Ihnen ein kurzes Gespräch, damit wir alles Weitere klären?"
        return [
            letter(
                "Nächsten Schritt vorschlagen",
                f"{thanks} Das freut mich sehr. {ask} Ich kann zum Beispiel am ….{more}",
                f"{thanks} Das freut uns sehr. {ask} Wir können zum Beispiel am ….{more}",
            )
        ]
    if kind == "decline":
        later = "Falls sich später etwas ergibt, freue ich mich, wenn Sie an mich denken." if job else "Falls sich das ändert, melden Sie sich gern."
        return [
            letter(
                "Freundlich abschließen",
                f"vielen Dank für Ihre offene Antwort. {later} Ihnen alles Gute.",
                "vielen Dank für Ihre offene Antwort. Falls sich das ändert, melden Sie sich gern. Ihnen alles Gute.",
            )
        ]
    if kind == "stop":
        return [
            letter(
                "Bestätigen",
                "vielen Dank für Ihre Nachricht. Ich habe Ihre Daten gesperrt und schreibe Ihnen nicht mehr. Bitte entschuldigen Sie die Störung.",
                "vielen Dank für Ihre Nachricht. Wir haben Ihre Daten gesperrt und schreiben Ihnen nicht mehr. Bitte entschuldigen Sie die Störung.",
            )
        ]
    return []  # nothing to answer yet
