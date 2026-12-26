"""'Zahnarzt samstags', 'Restaurant Montag Abend', 'Fitnessstudio 24 Stunden': what somebody says about the time, checked against opening hours.

First the hours on the map count, then those the website writes. A place that is closed then is ruled out, one that says nothing stays open."""

import re
from functools import lru_cache

from reachpilot.embed import fold
from reachpilot.hours import MIDNIGHT, Week, clock, read

DAY_NAMES = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
_LOW = tuple(d.lower() for d in DAY_NAMES)
_DAY_WORD = re.compile(rf"\b({'|'.join(_LOW)}|sonnabend)(s?sprechstunden?|s|nachmittags?|abends?|vormittags?|morgens?|mittags?)?\b")
_PART = (  # what is said -> the minute of the day at which it has to be open
    (r"\b(?:nachts|spaetnachts|nach mitternacht)\b", 25 * 60, "nachts"),
    (r"\babends?(?:sprechstunden?|termine?n?)?\b", 18 * 60 + 30, "abends"),
    (r"\bmittags?\b|\bmittagspause\b", 12 * 60 + 30, "mittags"),
    (r"\b(?:frueh ?)?morgens\b|\bfruehmorgens\b", 8 * 60, "morgens"),
)
_ALWAYS = re.compile(r"\b(?:24 ?(?:stunden|h)|24/7|rund um die uhr|24 hours)\b")
_AFTER = re.compile(r"\b(nach|ab|bis|um|after|until|from) (\d{1,2})(?:[:.](\d{2}))? ?(?:uhr|h\b|pm\b)?(?! ?(?:euro|personen|leute|km|jahre|\d))")
_OPEN = re.compile(r"\b(?:offen\w*|geoeffnet\w*|auf(?:haben|hat)|oeffnungszeit\w*|\w*sprechstunden?|open)\b")


def times_in(text: str, visit: bool = True) -> str:
    """The wish in one short form: 'samstags geöffnet', 'montags abends geöffnet', 'nach 20 Uhr geöffnet'. Empty if no time is named.

    visit: people go there at that time, so 'am Samstag' is enough. Otherwise it has to be said that the place is open then."""
    low = fold(text)
    if not visit and not _OPEN.search(low):
        return ""
    if _ALWAYS.search(low):
        return "rund um die Uhr geöffnet"
    days = [DAY_NAMES[_LOW.index("samstag" if m[1] == "sonnabend" else m[1])].lower() + "s" for m in _DAY_WORD.finditer(low)]
    if re.search(r"\bam wochenende\b|\bwochenends\b|\bat (?:the )?weekend", low):
        days = ["am Wochenende"]
    rest = _DAY_WORD.sub(lambda m: f" {m[2] or ''} ", low)
    clock_ = next((m for m in _AFTER.finditer(rest) if int(m[2]) <= 24 and (m[1] != "um" or "uhr" in m[0])), None)
    if clock_ and "uhr" in clock_[0] or clock_ and _OPEN.search(low):
        minute = f":{clock_[3]}" if clock_[3] and clock_[3] != "00" else ""
        part = f"{ {'after': 'nach', 'until': 'bis', 'from': 'ab'}.get(clock_[1], clock_[1]) } {int(clock_[2])}{minute} Uhr".strip()
    else:
        part = next((name for pattern, _, name in _PART if re.search(pattern, rest)), "")
    if not days and (not part or (part in ("morgens", "mittags") and not _OPEN.search(low))):
        return ""
    return " ".join(x for x in [" und ".join(dict.fromkeys(days)), part, "geöffnet"] if x)


_TIME_WORDS = re.compile(
    rf"\b(?:am |jeden |auch |die |das |der )*(?:{'|'.join(_LOW)}|sonnabend)"
    r"(?:s?sprechstunden?|s|nachmittags?|abends?|vormittags?|morgens?|mittags?)?\b|"
    r"\b(?:am )?wochenende\b|\babends?(?:sprechstunden?|termine?n?)?\b|\b(?:frueh)?morgens\b|\bmittags?\b|\bnachts\b|"
    r"\b(?:nach|ab|bis|um) \d{1,2}(?:[:.]\d{2})? ?(?:uhr|h)\b|\b24 ?(?:stunden|h)\b|\b24/7|\brund um die uhr\b|"
    r"\b(?:noch |immer )?(?:offen(?:e[nrms]?)?|geöffnet\w*|geoeffnet\w*|öffnungszeiten|oeffnungszeiten|open)(?: (?:hat|haben|ist|sind))?\b",
    re.I,
)


def without_times(text: str) -> str:
    """'mit Terrasse sonntags offen in Köln' -> 'mit Terrasse in Köln'"""
    return re.sub(r"\s{2,}", " ", _TIME_WORDS.sub(" ", text)).strip()


_DAYS = "|".join(f"{d}s" for d in _LOW)
SHAPE = (  # how times_in writes a wish
    rf"rund um die Uhr geöffnet|(?=\S+ .*geöffnet)(?:(?:{_DAYS})(?: und (?:{_DAYS}))*|am Wochenende)?"
    r"(?: ?(?:morgens|mittags|abends|nachts|(?:nach|ab|bis|um) \d{1,2}(?::\d{2})? Uhr))? geöffnet"
)
_SHAPE = re.compile(SHAPE, re.I)


def is_time(criterion: str) -> bool:
    return bool(_SHAPE.fullmatch(criterion))


def _wanted(criterion: str) -> tuple[list[int], int | None, bool]:
    """days, minute of the day, all day long"""
    low = fold(criterion)
    if "rund um die uhr" in low:
        return list(range(7)), None, True
    days = [5, 6] if "wochenende" in low else [i for i, d in enumerate(_LOW) if d in low]
    if m := re.search(r"\b(nach|ab|bis|um) (\d{1,2})(?::(\d{2}))? uhr", low):
        minute = int(m[2]) * 60 + int(m[3] or 0)
        minute += MIDNIGHT if minute < 5 * 60 else 0  # "bis 2 Uhr" is in the night
        return days, minute - 1 if m[1] == "bis" else minute, False
    return days, next((at for _, at, name in _PART if name in low), None), False


def _open_at(week: Week, day: int, minute: int | None) -> bool:
    if minute is None:
        return bool(week.days[day])
    return any(a <= minute < b or a <= minute - MIDNIGHT < b for a, b in week.days[day]) or any(
        a <= minute + MIDNIGHT < b for a, b in week.days[(day - 1) % 7]
    )


def _shown(week: Week, days: list[int]) -> str:
    said = []
    for d in days:
        spans = ", ".join(f"{clock(a)}–{clock(b)}" for a, b in week.days[d])
        said.append(f"{DAY_NAMES[d]} {spans or 'geschlossen'}")
    return "; ".join(said)


def check(criterion: str, week: Week) -> tuple[bool, str]:
    """Is it open then, and what the hours of these days are."""
    days, minute, always = _wanted(criterion)
    if always:
        whole = all(sum(b - a for a, b in spans) >= MIDNIGHT for spans in week.days)
        return whole, "24 Stunden am Tag" if whole else _shown(week, [0])
    if days:  # "am Wochenende": one of the two days is enough
        good = [d for d in days if _open_at(week, d, minute)]
        return (bool(good) if "ochenende" in criterion else len(good) == len(days)), _shown(week, good or days)
    good = [d for d in range(7) if _open_at(week, d, minute)]  # "abends": at least on some days
    return bool(good), _shown(week, good[:2] or [d for d in range(7) if week.days[d]][:1] or [0])


_SITE_DAY = r"(montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonnabend|sonntag|mo|di|mi|do|fr|sa|so)(?:s|e)?\b\.?"
_SITE = re.compile(
    rf"(?:\b{_SITE_DAY}(?:\s*(-|–|bis|&|und|\+|/|,)\s*{_SITE_DAY})?|\b(taeglich|jeden tag|7 tage)\b)"
    r"|(\d{1,2})(?:[:.](\d{2}))?\s*(?:uhr|h)?\s*(?:-|–|bis)\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:uhr|h\b)?|\b(geschlossen|ruhetag|closed)\b"
)


def _day(word: str) -> int:
    return 5 if word == "sonnabend" else next(i for i, d in enumerate(_LOW) if d.startswith(word))


@lru_cache(maxsize=500)
def site_week(body: str) -> Week | None:
    """'Mo – Fr 9 – 18 Uhr, Samstag 10 – 14 Uhr, sonntags geschlossen' as a website writes it. Several lists on one page are put together."""
    low = fold(body)
    week, known = Week(), set()
    days, at, listing = [], -99, False  # listing: the last thing read was a day
    for m in _SITE.finditer(low):
        if m[1]:
            first = _day(m[1])
            second = _day(m[3]) if m[3] else first
            new = [(first + i) % 7 for i in range((second - first) % 7 + 1)] if m[2] in ("-", "–", "bis") else [first, second]
            days = [*days, *new] if listing and re.fullmatch(r"[\s,&+/]*(?:und)?[\s,]*", low[at : m.start()]) else new
            at, listing = m.end(), True
        elif m[4]:
            days, at, listing = list(range(7)), m.end(), True
        elif m[5]:
            listing = False
            a, b = int(m[5]) * 60 + int(m[6] or 0), int(m[7]) * 60 + int(m[8] or 0)
            a_time = a < MIDNIGHT and b <= MIDNIGHT and a != b and (b > a or b < 8 * 60) and (m[6] or m[8] or "uhr" in m[0])
            if m.start() - at < 40 and days and a_time:
                for d in set(days):
                    week.days[d] = sorted({*week.days[d], (a, b if b > a else b + MIDNIGHT)})
                known |= set(days)
                at = m.end()
        elif m[9] and m.start() - at < 25 and days:
            known |= set(days)
            at, listing = m.end(), False
    if len(known) < 5:
        return None
    return week


def open_then(criterion: str, raw: dict, body: str = "") -> dict | None:
    """The verdict on a wish about the time, with the hours it rests on, or nothing if nobody states them."""
    if not is_time(criterion):
        return None
    if week := read(raw.get("opening_hours") or ""):
        good, hours = check(criterion, week)
        return {"verdict": "yes" if good else "no", "evidence": f"Karte: {hours}"}
    if body and (week := site_week(body)):
        good, hours = check(criterion, week)
        if good or any(week.days):
            return {"verdict": "yes" if good else "no", "evidence": f"Website: {hours}"}
    return None


_EVERY = {"morgens": "in the morning", "mittags": "at lunchtime", "abends": "in the evening", "nachts": "at night"}
_ENGLISH = dict(zip(DAY_NAMES, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), strict=True))


def in_english(line: str) -> str:
    """'samstags abends geöffnet' -> 'open on Saturdays in the evening', 'Karte: Samstag geschlossen' -> 'Map: Saturday closed'"""
    if line.startswith(("Karte: ", "Website: ")):
        out = re.sub("|".join(DAY_NAMES), lambda m: _ENGLISH[m[0]], line.replace("Karte: ", "Map: ", 1))
        return out.replace("geschlossen", "closed").replace("24 Stunden am Tag", "24 hours a day")
    if line == "rund um die Uhr geöffnet":
        return "open around the clock"
    out = re.sub(r" ?geöffnet$", "", line).replace("am Wochenende", "at the weekend")
    out = re.sub(r"\b(\w+tag)s\b", lambda m: f"on {_ENGLISH.get(m[1].title(), m[1])}s", out).replace(" und on ", " and ")
    small = {"nach": "after", "ab": "from", "bis": "until", "um": "at"}
    out = re.sub(r"\b(nach|ab|bis|um) (\d+)(:\d+)? Uhr", lambda m: f"{small[m[1]]} {m[2]}{m[3] or ':00'}", out)
    return "open " + re.sub("|".join(_EVERY), lambda m: _EVERY[m[0]], out)
