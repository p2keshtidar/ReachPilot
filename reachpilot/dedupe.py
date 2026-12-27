"""Recognise the same organisation across sources and runs."""

import re

from reachpilot.embed import fold
from reachpilot.geo import km_between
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
            _absorb(kept, c)
        for table, keys in ((names, {name}), (sites, {site, _site(kept)} - {""})):
            for key in keys:
                if all(k is not kept for k in table.setdefault(key, [])):
                    table[key].append(kept)
    return out
