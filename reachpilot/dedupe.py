"""Recognise the same organisation across sources and runs."""

import re
from urllib.parse import urlsplit

from reachpilot.embed import fold
from reachpilot.sources.base import Candidate

# Domains shared by many employers (applicant tracking systems, job boards) say nothing about identity.
SHARED_DOMAINS = {
    "smartrecruiters.com",
    "personio.de",
    "personio.com",
    "softgarden.io",
    "dvinci-hr.com",
    "workday.com",
    "myworkdayjobs.com",
    "successfactors.com",
    "successfactors.eu",
    "sapsf.eu",
    "teamtailor.com",
    "join.com",
    "recruitee.com",
    "greenhouse.io",
    "lever.co",
    "stepstone.de",
    "indeed.com",
    "linkedin.com",
    "xing.com",
    "arbeitsagentur.de",
    "google.com",
    "facebook.com",
    "instagram.com",
}
_TWO_LEVEL = {"co.uk", "com.au", "co.at", "or.at", "com.tr", "co.jp"}
_LEGAL = re.compile(r"\b(gmbh|mbh|ag|kg|ohg|ug|se|e\.?\s?k|e\.?\s?v|co|ltd|inc|haftungsbeschraenkt)\b\.?")


def registrable_domain(url: str) -> str:
    if "://" not in url:
        url = "http://" + url
    host = fold(urlsplit(url).hostname or "")
    labels = [x for x in host.split(".") if x]
    if labels and labels[0] == "www":
        labels = labels[1:]
    n = 3 if ".".join(labels[-2:]) in _TWO_LEVEL else 2
    return ".".join(labels[-n:])


def slug(text: str) -> str:
    t = _LEGAL.sub(" ", fold(text))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def name_key(c: Candidate) -> str:
    return f"{slug(c.name)}|{slug(c.city)}"


def call_title(c: Candidate) -> str:
    """A town that asks for two offers is two matches: what counts is the call, not the town hall."""
    occasion = c.raw.get("occasion") or {}
    return slug(occasion["title"])[:90] if occasion.get("kind") == "call" else ""


def dedupe_key(c: Candidate) -> str:
    if call := call_title(c):
        return f"{name_key(c)}|{call}"
    if c.website:
        dom = registrable_domain(c.website)
        if dom and dom not in SHARED_DOMAINS:
            return dom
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


def merge_candidates(cands: list[Candidate]) -> list[Candidate]:
    """Same organisation = same registrable domain OR same normalised name and city."""
    index: dict[str, Candidate] = {}
    out: list[Candidate] = []
    for c in cands:
        keys = all_keys(c)
        kept = next((index[k] for k in keys if k in index), None)
        if kept is None:
            kept = c.model_copy(deep=True)
            out.append(kept)
        else:
            _absorb(kept, c)
        for k in keys | all_keys(kept):
            index[k] = kept
    return out
