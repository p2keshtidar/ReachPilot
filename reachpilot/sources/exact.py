"""Kinds of places people ask for by name: 'Kinderarzt' is not any doctor, 'Tennis' not any sports club. The table is in kinds.txt."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from reachpilot.embed import fold

WHERE = {  # where a name is worth something: 'Tennis' in the name of a car park is not
    "sport": ['["club"]', '["leisure"~"^(sports_centre|sports_hall|stadium|ice_rink|horse_riding|club|dance)$"]'],
    "gym": ['["club"]', '["leisure"~"^(sports_centre|sports_hall|fitness_centre|club|dance)$"]', '["shop"]'],
    "grocer": ['["shop"~"^(supermarket|convenience|deli|greengrocer|grocery|food|general|spices|seafood|butcher|variety_store|yes)$"]'],
    "shop": ['["shop"]', '["craft"]'],
    "wear": ['["shop"~"^(clothes|boutique|fashion|fashion_accessories|underwear|lingerie|wedding|department_store|second_hand|general|yes)$"]'],
    "office": ['["office"]', '["craft"]'],
    "health": ['["amenity"~"^(doctors|clinic|dentist|hospital)$"]', '["healthcare"]'],
    "food": ['["amenity"~"^(restaurant|cafe|bar|pub|fast_food|biergarten|nightclub|hookah_lounge)$"]'],
    "fun": [
        '["leisure"~"^(indoor_play|bowling_alley|miniature_golf|amusement_arcade|water_park|sauna|resort|beach_resort|swimming_area|park|garden)$"]',
        '["tourism"~"^(attraction|theme_park|museum|zoo)$"]',
        '["amenity"~"^(theatre|cinema|arts_centre|events_venue|community_centre|social_centre|nightclub|public_bath|studio|marketplace)$"]',
    ],
    "school": ['["amenity"~"^(school|kindergarten|college|childcare|dancing_school|music_school)$"]'],
    "stay": ['["tourism"~"^(hotel|hostel|guest_house|apartment|chalet|camp_site|caravan_site|motel|alpine_hut)$"]'],
    "rental": ['["amenity"~"rental"]'],
    "works": ['["man_made"="works"]', '["industrial"]'],
    "playground": ['["leisure"="playground"]'],
    "site": ['["building"]', '["landuse"]', '["office"]', '["amenity"~"^(veterinary|social_facility|animal_station)$"]'],
}
OTHER_TRADES = {"car", "bakery", "butcher", "optician", "funeral_directors", "travel_agency"}  # "Autohaus Wollertz" sells no wool
CLUB = re.compile(
    r"verein|\be\. ?V\b|clubs?\b|klub|freunde|gemeinschaft|turner(?:bund|schaft)|\b(?:TSV|TV|SV|SC|FC|FV|TuS|TSG|SG|VfL|VfB|DJK|MTV|SpVgg|HSG|JSG|TG|"
    r"TGS|TSC|VC|BC|HC|LG|LC|ASV|ESV|PSV|SKV|SSV|KSV|FSV|SF|SKG|SKC|VfR|TTC|BSC|SVE?)\b",
    re.I,
)


IN_A_GYM = re.compile(r"yoga|pilates|crossfit|box|judo|karate|taekwondo|aikido|jiu|kung|dance|dancing")


@dataclass(frozen=True)
class Exact:
    name: str
    words: tuple[str, ...]
    rules: tuple[str, ...]
    never: str = ""  # what a place of this kind is not called: no eye specialist for somebody who needs a family doctor
    alone: bool = True  # False: others offer it too
    special: tuple[str, ...] = ()  # words that say more than the kind: not every dancing school teaches salsa
    sure: tuple[str, ...] = ()  # the rules that prove the kind; the others only make it possible
    club: bool = False  # only a club will do
    weak: tuple[str, ...] = ()  # words that ask for the kind but prove nothing on a website: every family doctor speaks of allergies

    def said_in(self, low: str) -> list[str]:
        """The words of a folded text that ask for this kind."""
        return [m[0] for w in self.words for m in re.finditer(_pattern(w), low)]

    @property
    def telling(self) -> list[str]:
        """The words that stand for the trade itself, without the star: 'schlosshotel*', but not 'schloss', which is also the way to it."""
        return [w[:-1] for w in self.words if w[-1] == "*" and w not in self.special + self.weak]

    def called(self, low: str) -> bool:
        """Whether a folded name has one of these words."""
        return any(re.search(rf"(?<!\w){re.escape(w)}", low) for w in self.telling)

    def says_more(self, low: str) -> bool:
        return any(re.search(_pattern(w), low) for w in self.special)


@lru_cache(maxsize=4000)
def _pattern(word: str) -> str:
    """'tennis' stands alone or bent, 'tennisclub*' has any ending, and '=schloss' none: a 'Schlosser' lives in no castle."""
    if word[0] == "=":
        return rf"(?<![\w-]){re.escape(word[1:])}(?![\w-])"
    end = r"[\w-]*" if word.endswith("*") else r"(?:e|n|en|s|es|er|ern|in|innen)?"
    return rf"(?<![\w-]){re.escape(word.rstrip('*'))}{end}(?![\w-])"


def _conditions(way: str) -> list[str]:
    """'shop=car & second_hand=yes|only' -> one question; 'sport=tennis' -> clubs and halls for tennis, but no single pitch."""
    pairs = [part.strip().split("=", 1) for part in re.split(r"\s&\s", way)]
    ask = "".join(f'["{k.strip()}"~"(^|;) ?({v.strip()}) ?(;|$)",i]' for k, v in pairs)
    if pairs[0][0] == "sport" and len(pairs) == 1:
        return [f"{base}{ask}" for base in WHERE["gym" if IN_A_GYM.search(pairs[0][1]) else "sport"]]
    return [ask]


def _names(text: str) -> list[str]:
    """'fun+sport: minigolf ;; playground: indoor': one pattern for some sorts of places and another one for others."""
    parts = [part.partition(":") for part in text.split(" ;; ") if part.strip()]
    return [f'{base}["name"~"{pattern.strip()}",i]' for where, _, pattern in parts for w in where.split("+") for base in WHERE[w.strip()]]


def _read() -> tuple[dict[str, Exact], dict[str, Exact]]:
    """The exact kinds, and more words for kinds that are known already."""
    out, words_only = {}, {}
    for line in (Path(__file__).parents[1] / "kinds.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, words, ways, names, never = [*(x.strip() for x in re.split(r"\s\|(?=\s|$)", line, maxsplit=4)), "", "", ""][:5]
        ways = [w.strip() for w in ways.split(";") if "=" in w]
        sure = [r for way in ways if way[0] != "?" for r in _conditions(way)]
        rules = [*sure, *(r for way in ways if way[0] == "?" for r in _conditions(way[1:])), *_names(names)]
        words, alone, club, name = [w.strip() for w in words.split(",") if w.strip()], name[0] != "~", name[0] == "!", name.lstrip("~!")
        said, special = tuple(w.lstrip("+-") for w in words), tuple(w[1:] for w in words if w[0] == "+")
        weak = tuple(w[1:] for w in words if w[0] == "-")
        kind = Exact(name.lstrip("="), said, tuple(dict.fromkeys(rules)), never, alone, special, tuple(dict.fromkeys(sure)), club, weak)
        (words_only if name[0] == "=" else out)[fold(kind.name)] = kind
    return out, words_only


EXACT, MORE_WORDS = _read()


def is_strict(name: str) -> bool:
    """Whether there is something that a place of this kind must not be."""
    known = EXACT.get(fold(name.strip())) or MORE_WORDS.get(fold(name.strip()))
    return bool(known) and (fold(known.name) in EXACT or bool(known.never))


def is_other(names: list[str], tags: dict[str, str]) -> bool:
    """A place the rules found although its name or speciality says it is something else, for all of these kinds."""
    kinds = [EXACT.get(fold(n.strip())) or MORE_WORDS.get(fold(n.strip())) for n in names]
    return bool(kinds) and all(k is not None and _says_no(k, tags) for k in kinds)


def _says_no(kind: Exact, tags: dict[str, str]) -> bool:
    name, field, rules = tags.get("name", ""), tags.get("healthcare:speciality", ""), " ".join(kind.rules)
    if kind.club and "club" not in tags and not CLUB.search(name):
        return True
    if tags.get("shop") in OTHER_TRADES and rules and tags["shop"] not in rules and "craft" not in tags:
        return True
    if not kind.never:
        return False
    if "healthcare" not in rules:
        return bool(re.search(kind.never, name, re.I))
    if re.search(kind.never, f"{tags.get('amenity', '')} {tags.get('healthcare', '')}", re.I):  # a dentist with "general" as his field
        return True
    if any(re.search(m[1], name, re.I) for r in kind.rules if (m := re.search(r'\["name"~"(.+)",i\]', r))):
        return False  # "Fachärztin für Allgemeinmedizin und Kardiologie"
    return bool(re.search(kind.never, name, re.I) or ("general" not in field and "family" not in field and re.search(kind.never, field, re.I)))


def rules_of(name: str) -> tuple[str, ...]:
    """The questions for the map, empty for every kind that is not in the table."""
    kind = EXACT.get(fold(name.strip()))
    return kind.rules if kind else ()
