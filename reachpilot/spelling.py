"""Typing errors in what somebody asks for: 'fahrad werkstat' means Fahrrad and Werkstatt.

Only words that nobody here knows are changed, and only into the name of a place or a thing people look for. A wrong correction is worse
than none, so the first letter has to be right and only one letter may be wrong, two in a long word."""

import re
from functools import lru_cache
from pathlib import Path

from reachpilot.embed import fold

SHORT, LONG = 6, 11  # letters from which one, and from which two of them may be wrong
_WORD = re.compile(r"[^\W\d_]+")
_ENDING = re.compile(r"(?:e|n|s|t|en|er|es|em|ern|in|innen|chen|lein|isch\w*|ung|ungen|rei|ei|r|ur)?")
_RIGHT = {"butcher", "precise", "flutter", "aussage", "besondere", "besonders", "besonderen"}  # close to something else by accident
_MORE = """Restaurant Fahrrad Rechtsanwalt Rechtsanwältin Autowerkstatt Handwerker Krankenhaus Schwimmbad Schwimmhalle Kindergarten Psychotherapeut
Psychologe Orthopäde Gynäkologe Urologe Kardiologe Neurologe Dermatologe Hautarzt Frauenarzt Kieferorthopäde Physiotherapeut Osteopath Ergotherapie
Logopädie Krankengymnastik Massage Friseur Kosmetik Wohnung Unterkunft Pension Terrasse Parkplatz Hochzeit Geburtstag Konditorei Metzgerei Fleischerei
Buchhandlung Bibliothek Gärtnerei Baumarkt Möbelhaus Juwelier Goldschmied Schlüsseldienst Umzugsunternehmen Entrümpelung Reinigung Versicherung
Immobilienmakler Steuerberaterin Übersetzer Dolmetscher Architekt Ingenieurbüro Installateur Klempner Sanitär Heizungsbauer Dachdecker Fliesenleger
Parkett Trockenbau Zimmerei Tischlerei Glaserei Elektriker Photovoltaik Wärmepumpe Kletterhalle Bowlingbahn Reitstall Tanzschule Musikschule
Sprachschule Fahrschule Volkshochschule Nachhilfe Campingplatz Ferienwohnung Jugendherberge Reisebüro Apotheke Drogerie Supermarkt Bäckerei"""


def _words_of(name: str) -> set[str]:
    text = (Path(__file__).parent / name).read_text(encoding="utf-8")
    return {w for line in text.splitlines() if not line.startswith("#") for w in re.findall(r"[a-z]{4,}", fold(line))}


@lru_cache(maxsize=1)
def targets() -> dict[str, dict[str, str]]:
    """What a word can be corrected into, by its first letter: folded -> as it is written."""
    from reachpilot.concepts import TREE
    from reachpilot.sources.exact import EXACT
    from reachpilot.sources.kinds import INDUSTRY_NAMES

    out: dict[str, dict[str, str]] = {}
    names = [*INDUSTRY_NAMES, *(e.name for e in EXACT.values()), *(c.micro[0] for c in TREE), *_MORE.split()]
    for word in (w for name in names for w in _WORD.findall(name)):
        low = fold(word)
        if len(low) >= SHORT and word[:1].isupper():
            out.setdefault(low[0], {}).setdefault(low, word)
    return out


@lru_cache(maxsize=1)
def known() -> set[str]:
    from reachpilot.named import FILLER, _heads

    found = {low for words in targets().values() for low in words} | set(_heads()) | FILLER
    for name in ("kinds.txt", "same.txt", "facts.txt", "catalog.txt", "phrases.txt", "audiences.txt"):
        found |= _words_of(name)
    return found


def distance(a: str, b: str, most: int) -> int:
    """Letters that are wrong, missing, too many or swapped with their neighbour. Stops counting beyond most."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    before, last = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        now = [i]
        for j, y in enumerate(b, 1):
            cost = min(last[j] + 1, now[j - 1] + 1, last[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            now.append(cost)
        if min(now) > most:
            return most + 1
        before, last = last, now
    return last[-1]


@lru_cache(maxsize=2000)
def right(word: str) -> str:
    """The word that was meant, or nothing if this one is fine or could be anything."""
    from reachpilot.named import _known_codes

    low = fold(word)
    if len(low) < SHORT or low in known() or low in _RIGHT or _known_codes(word) or _known_codes(word.title()):
        return ""
    if any(_fine(low, w) for w in _near(low[:4])):
        return ""
    most = 2 if len(low) >= LONG else 1
    found = sorted((distance(low, w, most), w, name) for w, name in targets().get(low[0], {}).items() if abs(len(w) - len(low)) <= most)
    if not found or found[0][0] > most or (len(found) > 1 and found[1][0] == found[0][0] and found[1][1][:5] != found[0][1][:5]):
        return ""
    return found[0][2]


@lru_cache(maxsize=4000)
def _near(start: str) -> list[str]:
    return [w for w in known() if w.startswith(start)]


def _fine(low: str, word: str) -> bool:
    """Bent or put together from words that are known: 'Werkstätten', 'Fahrradgeschäft'. Not 'Kinderazt'."""
    if low.endswith("in") and word[: len(low) - 2] == low[:-2] and len(word) < len(low):  # "Gynäkologin"
        return True
    if not low.startswith(word):
        return False
    rest = low[len(word) :]
    return bool(_ENDING.fullmatch(rest)) or any(
        r in known() or any(_ENDING.fullmatch(r[len(w) :]) for w in _near(r[:4]) if r.startswith(w))
        for r in (rest, re.sub(r"^(?:s|n|en|er|es)", "", rest))
        if len(r) > 3
    )


def mended(text: str) -> str:
    """The same text with its typing errors corrected. Small letters stay small."""

    def fix(m: re.Match) -> str:
        better = right(m[0])
        return m[0] if not better else better.lower() if m[0][:1].islower() else better

    return _WORD.sub(fix, text)
