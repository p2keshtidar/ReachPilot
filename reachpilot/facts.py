"""What mappers note about a place in one word, and how people ask for it: 'Terrasse', 'barrierefrei', 'vegan', 'persische Küche'.

A fact on the map proves a wish even if the website says nothing about it, or if there is no website. It can also rule a place out:
'Hunde erlaubt: nein'. The table of facts is facts.txt."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from reachpilot.embed import fold
from reachpilot.food import serves

_NO = {"no", "none", "0"}
_UNSURE = {"", "limited", "unknown", "fixme", "unset"}
LANGUAGES = {
    "tuerkisch|turkish": ("tr", "Türkisch", "Turkish"),
    "englisch|english": ("en", "Englisch", "English"),
    "arabisch|arabic": ("ar", "Arabisch", "Arabic"),
    "russisch|russian": ("ru", "Russisch", "Russian"),
    "franzoesisch|french": ("fr", "Französisch", "French"),
    "spanisch|spanish": ("es", "Spanisch", "Spanish"),
    "italienisch|italian": ("it", "Italienisch", "Italian"),
    "polnisch|polish": ("pl", "Polnisch", "Polish"),
    "farsi|persisch|persian": ("fa", "Persisch", "Persian"),
    "ukrainisch|ukrainian": ("uk", "Ukrainisch", "Ukrainian"),
    "rumaenisch|romanian": ("ro", "Rumänisch", "Romanian"),
    "griechisch|greek": ("el", "Griechisch", "Greek"),
    "portugiesisch|portuguese": ("pt", "Portugiesisch", "Portuguese"),
    "vietnamesisch|vietnamese": ("vi", "Vietnamesisch", "Vietnamese"),
    "chinesisch|chinese": ("zh", "Chinesisch", "Chinese"),
    "niederlaendisch|dutch": ("nl", "Niederländisch", "Dutch"),
    "gebaerdensprache|sign language": ("gsg", "Gebärdensprache", "sign language"),
}


@dataclass(frozen=True)
class Fact:
    wish: re.Pattern
    tags: tuple[tuple[str, re.Pattern | None], ...]
    german: str
    english: str

    def said(self, raw: dict) -> bool | None:
        """True or False if the map says so, None if it says nothing."""
        answers = [_answer(str(raw[tag]).lower(), values) for tag, values in self.tags if raw.get(tag) is not None]
        return True if True in answers else False if False in answers else None


def _answer(value: str, values: re.Pattern | None) -> bool | None:
    if values and values.search(value):
        return True
    if value in _NO:
        return False
    return None if values or value in _UNSURE else True


@lru_cache(maxsize=1)
def facts() -> list[Fact]:
    lines = (Path(__file__).parent / "facts.txt").read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        wish, tags, german, english = (x.strip() for x in line.split(" ; "))
        pairs = [t.partition("=") for t in tags.split(", ")]
        out.append(Fact(re.compile(wish), tuple((t, re.compile(v) if v else None) for t, _, v in pairs), german, english))
    return out


@lru_cache(maxsize=2000)
def _asked(wish: str) -> tuple[Fact, ...]:
    low = fold(wish)
    return tuple(f for f in facts() if f.wish.search(low))


def on_map(wish: str, raw: dict, i: int = 0) -> str:
    """'Karte: Außenplätze' for the wish 'mit Terrasse', or nothing. i: 0 German, 1 English."""
    for fact in _asked(wish):
        if fact.said(raw):
            return (f"Karte: {fact.german}", f"Map: {fact.english}")[i]
    for pattern, (code, german, english) in LANGUAGES.items():
        if raw.get(f"language:{code}") and re.search(pattern, fold(wish)) and str(raw[f"language:{code}"]).lower() not in _NO:
            return (f"Karte: Sprache {german}", f"Map: language {english}")[i]
    if raw.get("office") == "diplomatic" and re.match(r"\w+isch", low := fold(wish)) and re.search(rf"\b{low[:4]}", fold(raw.get("name", ""))):
        return (f"Karte: {raw['name']}", f"Map: {raw['name']}")[i]  # "iranisches Konsulat" is the one of the Republic of Iran
    # a shop has no kitchen, but mappers note where its goods come from: origin=russian
    menu = raw if raw.get("cuisine") else {"cuisine": raw["origin"]} if raw.get("origin") else None
    return (serves(wish, menu) if menu else "") or _kind(wish, raw, i)


def knows(wish: str) -> bool:
    """Whether the map could say something about this wish at all."""
    from reachpilot.named import kinds_in
    from reachpilot.sources.exact import EXACT

    return bool(_asked(wish)) or any((e := EXACT.get(fold(k))) and e.sure for k, _, _ in kinds_in(fold(wish)))


def denied(wish: str, raw: dict) -> str:
    """'Karte: Hunde erlaubt: nein', if the map says no and nothing on it says yes."""
    if on_map(wish, raw):
        return ""
    return next((f"Karte: {fact.german}: nein" for fact in _asked(wish) if fact.said(raw) is False), "")


def _kind(wish: str, raw: dict, i: int) -> str:
    """'Kegelbahn' is met by a place the map files under bowling alleys, 'Catering' by a caterer."""
    from reachpilot.named import is_all_of, kinds_in  # both know the kinds of places, and those know the food
    from reachpilot.sources.own_map import kinds_on_map, named_so

    low = fold(wish)
    if low.startswith("fachanwalt"):  # every one of them is a lawyer, but not the other way round
        return ""
    asked = [k for k, a, b in kinds_in(low) if is_all_of(k, low[a:b])]
    if found := next((k for k in asked if kinds_on_map(k, raw)), ""):
        return (f"Karte: {found}", f"Map: {found}")[i]
    return str(raw["name"]) if any(named_so(k, raw) for k in asked) else ""  # "Beispiel Play Indoor-Spielpark" says it with its name


def in_english(german: str) -> str:
    """'Karte: Außenplätze' -> 'Map: outdoor seating'"""
    words = {f"Karte: {f.german}": f"Map: {f.english}" for f in facts()}
    words |= {f"Karte: Sprache {g}": f"Map: language {e}" for _, g, e in LANGUAGES.values()}
    if german.endswith(": nein") and german[:-6] in words:
        return f"{words[german[:-6]]}: no"
    return words.get(german) or german.replace("Karte: ", "Map: ", 1)
