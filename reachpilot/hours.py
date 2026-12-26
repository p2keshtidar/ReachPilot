"""Opening hours from the open map, as a week the page can count with.

The map knows a whole language for them (https://wiki.openstreetmap.org/wiki/Key:opening_hours). Only plain weeks are read here.
Seasons, school holidays, "every second Monday" or a day without a time give no answer at all: a wrong "open now" costs somebody a trip."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache

DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
MIDNIGHT = 24 * 60
Span = tuple[int, int]  # minutes since midnight; the end may lie behind midnight

_DAY = "(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)"
_DAY_LIST = re.compile(rf"{_DAY}(?:\s*-\s*{_DAY})?(?:\s*,\s*{_DAY}(?:\s*-\s*{_DAY})?)*")
_TIME = r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})"
_TIME_LIST = re.compile(rf"{_TIME}(?:\s*,\s*{_TIME})*")


@dataclass
class Week:
    days: list[list[Span]] = field(default_factory=lambda: [[] for _ in DAYS])
    holiday: list[Span] | None = None  # None: the map does not say

    def data(self) -> dict:
        """For the page, which keeps the answer right while it stays open."""
        return {"d": self.days, "h": self.holiday}

    def rows(self) -> list[tuple[int, int, str]]:
        """Neighbouring days with the same times together: (0, 4, '09:00–18:00') is Monday to Friday."""
        out: list[tuple[int, int, str]] = []
        for i, spans in enumerate(self.days):
            text = ", ".join(f"{clock(a)}–{clock(b)}" for a, b in spans)
            if out and out[-1][2] == text:
                out[-1] = (out[-1][0], i, text)
            else:
                out.append((i, i, text))
        return out


def clock(minutes: int) -> str:
    return "24:00" if minutes == MIDNIGHT else f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def _days(text: str) -> tuple[set[int], bool] | None:
    chosen: set[int] = set()
    holiday = False
    for part in re.split(r"\s*,\s*", text):
        first, _, last = (x.strip() for x in part.partition("-"))
        if "PH" in (first, last):
            if last:
                return None
            holiday = True
        else:
            a, b = DAYS.index(first), DAYS.index(last or first)
            chosen |= {(a + i) % 7 for i in range((b - a) % 7 + 1)}
    return chosen, holiday


def _spans(text: str) -> list[Span] | None:
    out = []
    for h1, m1, h2, m2 in re.findall(_TIME, text):
        start, end = int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)
        if start >= MIDNIGHT or end > 2 * MIDNIGHT or int(m1) > 59 or int(m2) > 59 or start == end > 0:  # "12:00-12:00" is a slip
            return None
        out.append((start, end if end > start else end + MIDNIGHT))
    return sorted(out)


@lru_cache(maxsize=2000)
def read(text: str) -> Week | None:
    """'Mo-Fr 09:00-18:00; Sa 10:00-14:00; PH off' -> a week, or nothing if a part of it is not understood."""
    text = re.sub(r'"[^"]*"', "", text.split("||")[0]).strip().rstrip(";").strip()
    if not text:
        return None
    week, known = Week(), False
    for rule in text.split(";"):
        rest, first = rule.strip(), True
        if rest == "24/7":
            week, known = Week([[(0, MIDNIGHT)] for _ in DAYS], [(0, MIDNIGHT)]), True
            continue
        while rest:
            days = _DAY_LIST.match(rest)
            which = _days(days[0]) if days else (set(range(7)), False)
            if which is None:
                return None
            rest = rest[days.end() :].lstrip(" :") if days else rest
            times = _TIME_LIST.match(rest)
            if times:
                spans = _spans(times[0])
                rest = rest[times.end() :].strip()
            elif days and (closed := re.match(r"(?:off|closed)\b", rest)):
                spans, rest = [], rest[closed.end() :].strip()
            else:
                return None
            if spans is None or (rest and not rest.startswith(",")):
                return None
            rest = rest.lstrip(", ")
            for i in which[0]:  # after a semicolon a rule replaces the ones before it, after a comma it adds to them
                week.days[i] = spans if first else sorted({*week.days[i], *spans})
            if which[1]:
                week.holiday = spans if first or week.holiday is None else sorted({*week.holiday, *spans})
            known, first = known or bool(spans), False
    return week if known else None


@lru_cache(maxsize=20)
def holidays(year: int) -> frozenset[date]:
    """Public holidays in the whole of Germany. Those of single states are missing on purpose: the page says so."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    x = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * x) // 451
    easter = date(year, (h + x - 7 * m + 114) // 31, (h + x - 7 * m + 114) % 31 + 1)
    fixed = {date(year, *d) for d in ((1, 1), (5, 1), (10, 3), (12, 25), (12, 26))}
    return frozenset(fixed | {easter + timedelta(days=n) for n in (-2, 1, 39, 50)})


def odd_days(today: date) -> dict[str, bool]:
    """The next year of days on which the usual week does not count. True: a holiday, False: Christmas Eve and New Year's Eve."""
    years = (today.year, today.year + 1)
    out = {d.isoformat(): True for y in years for d in holidays(y)}
    return dict(sorted((out | {f"{y}-12-{d}": False for y in years for d in (24, 31)}).items()))


def spans_on(week: Week, day: date) -> list[Span] | None:
    """None: nobody knows, for example a holiday the map says nothing about."""
    if day in holidays(day.year):
        return week.holiday
    return None if (day.month, day.day) in ((12, 24), (12, 31)) else week.days[day.weekday()]


def is_open(week: Week | None, at: datetime) -> bool | None:
    if week is None:
        return None
    minute = at.hour * 60 + at.minute
    if any(minute + MIDNIGHT < end for _, end in spans_on(week, at.date() - timedelta(days=1)) or []):
        return True  # still open from yesterday evening
    today = spans_on(week, at.date())
    return None if today is None else any(a <= minute < b for a, b in today)
