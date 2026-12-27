"""Recognise the same organisation across sources and runs."""

import re
from functools import cached_property

from reachpilot.embed import fold
from reachpilot.geo import is_known_place, km_between
from reachpilot.named import FILLER, kinds_in
from reachpilot.sources.base import Candidate
from reachpilot.web.site import SHARED_DOMAINS, folder, is_shared, registrable_domain, site_of

_LEGAL = re.compile(r"\b(gmbh|mbh|ag|kg|ohg|ug|se|e\.?\s?k|e\.?\s?v|co|ltd|inc|haftungsbeschraenkt)\b\.?")


def slug(text: str) -> str:
    t = _LEGAL.sub(" ", fold(text))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def name_key(c: Candidate) -> str:
    return f"{slug(c.name)}|{slug(c.city)}"


def call_title(c: Candidate) -> str:
    """A town that asks for two offers is two matches: what counts is the call, not the town hall."""
    occasion = c.raw.get("occasion") or {}
    return slug(occasion["title"])[:90] if occasion.get("kind") == "call" else ""


def _site(c: Candidate) -> str:
    return site_of(c.website) if c.website and registrable_domain(c.website) not in SHARED_DOMAINS else ""


def dedupe_key(c: Candidate) -> str:
    """The website, if it belongs to nobody else: a town has a page for each of its libraries, a chain for each of its shops."""
    if call := call_title(c):
        return f"{name_key(c)}|{call}"
    if site := _site(c):
        return f"{site}|{slug(c.name)}" if is_shared(c.website) else site
    return name_key(c)


def all_keys(c: Candidate) -> set[str]:
    return {dedupe_key(c)} if call_title(c) else {dedupe_key(c), name_key(c)}


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b and a.strip().lower() == b.strip().lower())


def _absorb(kept: Candidate, c: Candidate) -> None:
    for field in ("city", "website", "title"):
        if not getattr(kept, field) and getattr(c, field):
            setattr(kept, field, getattr(c, field))
    for kind in ("email", "phone"):
        mine, theirs = getattr(kept, kind), getattr(c, kind)
        if not theirs:
            continue
        if not mine:
            setattr(kept, kind, theirs)
            if kept.legal_basis == "none":
                kept.legal_basis = c.legal_basis
        elif _same(mine, theirs):
            if kept.legal_basis == "none":
                kept.legal_basis = c.legal_basis  # same address: the consent belongs to it
        else:  # a different address keeps its own legal basis
            kept.extra_contacts.append({"kind": kind, "value": theirs, "legal_basis": c.legal_basis, "source_url": c.source_url})
    kept.extra_contacts += c.extra_contacts


def _apart(a: Candidate, b: Candidate, km: float) -> bool:
    """Both stand on the map, and there is more than this distance between them."""
    p, q = a.raw.get("_place") or {}, b.raw.get("_place") or {}
    return "lat" in p and "lat" in q and km_between(p["lat"], p["lon"], q["lat"], q["lon"]) > km


def _two_places(a: Candidate, b: Candidate) -> bool:
    """One name in one town, but two parish halls called 'Gemeindehaus'. The shops of a chain stay one match, and so do the vacancies of a firm."""
    chain = (_site(a) and _site(a) == _site(b)) or (a.raw.get("brand") and a.raw["brand"] == b.raw.get("brand"))
    return a.source == b.source == "openstreetmap" and not chain and _apart(a, b, 0.5)


def same_house(a: Candidate, b: Candidate) -> bool:
    """Two entries with one website: a hotel and its restaurant are one organisation, two swimming pools of a town are two."""
    if slug(a.name) == slug(b.name):
        return True
    return not _apart(a, b, 0.2) and (not is_shared(a.website or "") or folder(a.website) == folder(b.website or ""))


def _one_more(kept: Candidate, c: Candidate) -> None:
    kept.raw["_branches"] = kept.raw.get("_branches", 1) + c.raw.get("_branches", 1)


_VEHICLES = {"car", "car_repair", "car_parts", "motorcycle", "truck", "caravan", "tyres"}


class _Owner:
    """Whose place it is: the website says so, or the brand on the map. At a garage that is the make of the cars."""

    def __init__(self, c: Candidate) -> None:
        self.cand, self.site = c, _site(c)
        self.brand = "" if c.raw.get("shop") in _VEHICLES or c.raw.get("amenity") == "fuel" else slug(c.raw.get("brand") or "")

    @cached_property
    def words(self) -> set[str]:
        """What is left of a name without the kind of place and the town: 'happ' of 'Café Bäckerei Happ Fulda'."""
        low = fold(self.cand.name)
        for _, a, b in kinds_in(low):
            low = low[:a] + " " * (b - a) + low[b:]
        return {w.removesuffix("s") for w in slug(low).split("-") if len(w) > 1 and w not in FILLER} - set(slug(self.cand.city).split("-"))

    def in_common(self, other: "_Owner") -> str:
        if self.site and other.site:
            return self.site if self.site == other.site else ""
        return self.brand if self.brand == other.brand else ""

    def named_after(self, other: "_Owner", sign: str) -> set[str]:
        """The words both names have from the website or the brand: nothing for two offices of one town."""
        return {w for w in self.words & other.words if w in sign and not is_known_place(w)}

    def is_one_business(self, other: "_Owner", named: set[str]) -> bool:
        """Two shops of one baker, but not two merchants under the sign of one big chain."""
        return not self.words - named or not other.words - named or self.words == other.words


def every_firm_once(cands: list[Candidate]) -> list[Candidate]:
    """Whoever sells something writes to a firm and not to each of its shops. The first one stays and knows how many there are. Other places of one
    owner come after everybody else has had a turn."""
    first: list[_Owner] = []
    more: list[_Owner] = []
    for c in cands:
        new, chain, owned, known = _Owner(c), None, False, False
        for k in [*first, *more]:
            sign = k.in_common(new)
            owned = owned or bool(sign)
            if not sign and not new.site and not new.brand and k.cand.raw.get("_branches") and k.words == new.words:
                sign = k.site or k.brand  # a baker with several shops, and one more of the same name
            if sign and (named := k.named_after(new, sign)):
                chain = chain or k.cand
                if known := k.is_one_business(new, named):
                    break
        if chain:
            _one_more(chain, c)
        if not known:
            (more if owned else first).append(new)
            c.raw["_again"] = owned
    return [o.cand for o in [*first, *more]]


def merge_candidates(cands: list[Candidate]) -> list[Candidate]:
    """Same organisation = same name and town, or same website, and nothing on the map that speaks against it."""
    names: dict[str, list[Candidate]] = {}
    sites: dict[str, list[Candidate]] = {}
    out: list[Candidate] = []
    for c in cands:
        call = call_title(c)
        name, site = dedupe_key(c) if call else name_key(c), "" if call else _site(c)
        kept = next((k for k in names.get(name, []) if not _two_places(k, c)), None)
        kept = kept or next((k for k in sites.get(site, []) if same_house(k, c)), None)
        if kept is None:
            kept = c.model_copy(deep=True)
            out.append(kept)
        else:
            if _apart(kept, c, 0.2):
                _one_more(kept, c)
            _absorb(kept, c)
        for table, keys in ((names, {name}), (sites, {site, _site(kept)} - {""})):
            for key in keys:
                if all(k is not kept for k in table.setdefault(key, [])):
                    table[key].append(kept)
    return out
