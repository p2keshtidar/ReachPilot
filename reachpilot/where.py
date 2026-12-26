"""Where a search belongs: singles are on dating sites, flatmates on WG-Gesucht, owners of companies on LinkedIn.

where.txt says for each goal which sites fit and why. The app itself reads only sources that allow it. Everything else it prepares: a click opens
the search on that site with the words and the town filled in, and the first message lies ready. Nothing is fetched from there and nothing is
published."""

import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from reachpilot.concepts import ALL, TREE, Concept, get
from reachpilot.embed import fold
from reachpilot.named import asked
from reachpilot.profile import TargetProfile

_SLOTS = re.compile(r"\{(\w+)\}")
_SITE = re.compile(r"([a-z0-9-]+)(?: \(([^()]*)\))?")
WORDS = ("wahl", "art", "beruf")  # for the words of a search; "was" stands for those words once they are filled in


class Site(BaseModel):
    id: str
    name: str
    url: str
    account: Literal["yes", "no", "some"]
    finds: Literal["people", "ads", "firms", "groups", "events"]
    why: tuple[str, str]

    @property
    def filled(self) -> bool:
        """Whether the address takes the words. Otherwise the start page opens."""
        return "{was}" in self.url


class Search(BaseModel):
    """What where.txt says about one goal. What is empty comes from the goal above it."""

    was: str = ""
    sites: list[tuple[str, str]] = Field(default_factory=list)  # the site, and its own words for the search if it needs others
    never: list[str] = Field(default_factory=list)
    text: str = ""


class Place(BaseModel):
    """One site for one search, ready to be opened."""

    site: Site
    pattern: str  # its words with {was} still open: where.js fills them in again when the user changes the search
    words: str
    url: str


class Table(BaseModel):
    sites: dict[str, Site]
    searches: dict[str, Search]


def _slots(text: str, known: tuple[str, ...]) -> str:
    if unknown := set(_SLOTS.findall(text)) - set(known):
        raise ValueError(f"unknown word {unknown}")
    return text


def _names() -> set[str]:
    return {c.id.split("-", 1)[1] for c in TREE} | {f"={c.id}" for c in ALL}


def read(text: str) -> Table:
    sites: dict[str, Site] = {}
    searches: dict[str, Search] = {}
    names, site, now = _names(), None, Search()
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        try:
            if not line or line[0] == "#":
                continue
            if line.startswith("= "):
                name, title, url, account, finds = (x.strip() for x in line[2:].split(" | "))
                site = (name, title, _slots(url, ("was", "wo")), account, finds)
            elif site:
                german, english = (x.strip() for x in line.split(" | "))
                sites[site[0]] = Site(**dict(zip(("id", "name", "url", "account", "finds"), site, strict=True)), why=(german, english))
                site = None
            elif line[0] == "[":
                if (name := line.strip("[]")) not in names or name in searches:
                    raise ValueError("no such goal, or it stands here twice")
                now = searches[name] = Search()
            else:
                key, value = line.split("=", 1)
                if key == "sites":
                    parts = [_SITE.fullmatch(x.strip()) for x in value.split(",")]
                    now.sites = [(sites[m[1]].id, _slots(m[2] or "", ("was", *WORDS))) for m in parts]
                elif key == "not":
                    now.never = [x.strip() for x in value.split(",")]
                elif key == "was":
                    now.was = _slots(value.strip(), WORDS)
                elif key == "text":
                    now.text = value.strip().replace("\\n", "\n")
                else:
                    raise ValueError(f"unknown key {key!r}")
        except (KeyError, ValueError, TypeError) as e:
            raise ValueError(f"where.txt, Zeile {number}: {line[:80]!r} ({e})") from e
    return Table(sites=sites, searches=searches)


@lru_cache(maxsize=1)
def table() -> Table:
    return read((Path(__file__).parent / "where.txt").read_text(encoding="utf-8"))


@lru_cache(maxsize=1000)
def search_of(concept: str, mode: str = "") -> Search:
    """The line of the goal itself, and what it leaves open from the goal above and from the base plan."""
    plan = get(concept, mode)
    name = plan.id.split("-", 1)[1] if plan.base else ""
    found = [table().searches.get(x, Search()) for x in (name, name.split("--")[0], f"={plan.plan}")]
    never = list(dict.fromkeys(n for s in found for n in s.never))
    sites = next((s.sites for s in found if s.sites), [])
    return Search(
        was=next((s.was for s in found if s.was), ""),
        sites=[x for x in sites if not x[0].startswith(tuple(never))] if never else sites,
        never=never,
        text=next((s.text for s in found if s.text), ""),
    )


def _fill(pattern: str, words: dict[str, str]) -> str:
    return " ".join(_SLOTS.sub(lambda m: words.get(m[1], ""), pattern).split())


def _wish(profile: TargetProfile, plan: Concept) -> str:
    """What somebody has chosen in the form, or else the first thing they typed that says more than the goal."""
    chosen = [w for w in profile.picked if w.strip()]
    if not chosen and plan.door == "people":
        town = (profile.regions or [""])[0]
        typed = asked(profile.offer_summary, plan.industries, town, [*plan.goal, *plan.micro])
        chosen = typed.details or [w for w in plan.words if re.search(rf"\b{re.escape(fold(w))}", fold(profile.offer_summary))]
    return " ".join((chosen or [plan.micro[0] if plan.micro[0] and not re.search(r" (?:und|oder) |,", plan.micro[0]) else ""])[:2])


def words_of(profile: TargetProfile) -> dict[str, str]:
    plan = get(profile.concept, profile.mode)
    art = (profile.industries or plan.industries or [profile.supply or (profile.keywords or [""])[0]])[0]
    return {"wahl": _wish(profile, plan), "art": art, "beruf": (profile.job_titles or [""])[0]}


def link(site: Site, words: str, town: str) -> str:
    """Without words there is nothing to search for: then the page itself."""
    if not site.filled:
        return site.url.replace("{wo}", quote(town, safe=""))
    if not words:
        return re.match(r"https://[^/]+/", site.url)[0]
    return site.url.replace("{was}", quote(words, safe="")).replace("{wo}", quote(town, safe=""))


def searched(profile: TargetProfile) -> tuple[str, str]:
    """The words and the town the links start with. Both can be changed on the page."""
    was = _fill(search_of(profile.concept, profile.mode).was, words_of(profile))
    return was, re.sub(r"\s*\(.*\)", "", (profile.regions or [""])[0]).strip()


def places(profile: TargetProfile, first: Callable[[Site], bool] = lambda site: False) -> list[Place]:
    """The sites for this search, best first. A goal without a subject ("Partner für ein Hobby") leaves the words empty: then the user types them.

    first: which of them go to the front, because the user has an account there."""
    known, (was, town) = words_of(profile), searched(profile)
    out = []
    for name, own in search_of(profile.concept, profile.mode).sites:
        site, pattern = table().sites[name], _fill(own, known | {"was": "{was}"}) or "{was}"
        words = _fill(pattern, {"was": was})
        out.append(Place(site=site, pattern=pattern, words=words, url=link(site, words, town)))
    return sorted(out, key=lambda p: not first(p.site))


def first_words(profile: TargetProfile) -> str:
    """The first message to somebody found on one of these sites, with gaps for what only the user knows."""
    text = search_of(profile.concept, profile.mode).text
    town = (profile.regions or [""])[0]
    return text.replace("[Ort]", town) if town else text
