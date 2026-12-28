"""Many candidates, little reading time: the start pages of up to 160 organisations are skimmed in code, all at once.

There are 200 lawyers around Bonn, and the ones nearby are not the ones for tenancy law. Whoever names what the user needs is read
first; whoever shows what the user does not want goes last. No model is involved, so this takes seconds instead of minutes."""

import re
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import zip_longest

from reachpilot.agent.fit import is_absence, known_of, norm, stems_of
from reachpilot.embed import fold
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.times import is_time
from reachpilot.told import told
from reachpilot.web.fetcher import Fetcher, PageResult, first_page, start_url
from reachpilot.web.site import host, leads_to_the_same

MOST = 160
WORKERS = 32
FAR = 0.5  # what a match at the edge of the area loses; a need counts 1, a wish in the user's own words 0.3
AGAIN = 0.6  # another place of a firm that is on the list already stands behind everybody who shows as much and is no farther away
SECONDS = 25.0  # slow websites are not waited for
ENOUGH = 0.85  # once this share has answered, the rest gets three more seconds


def _names(criterion: str, body: str) -> bool:
    """All words that matter in the criterion are on the page, by their stem."""
    stems = stems_of(criterion)
    return bool(stems) and all(re.search(s, body) for s in stems)


def wishes(profile: TargetProfile) -> list[str]:
    """Not required, but good to find. Search words count for requests only: a customer does not mention the seller's product."""
    words = profile.keywords if profile.mode == "inquiry" else []
    known = {norm(x) for x in [*profile.industries, *profile.regions, *profile.must_have]}
    return [w for w in dict.fromkeys([*profile.nice_to_have, *words]) if norm(w) not in known]


def points(profile: TargetProfile, text: str, raw: dict | None = None) -> float:
    """+1 for every need the page or the map names, less for wishes, -1 for whatever contradicts a need."""
    low, total = norm(text), 0.0
    for criterion in profile.must_have:
        found = known_of(criterion, text, raw or {})
        if found and found["verdict"] != "unknown":
            total += 1.0 if found["verdict"] == "yes" else -1.0
        elif not is_absence(criterion) and _names(criterion, low):
            total += 0.8
    own = {norm(w) for w in [*profile.own_wishes(), *profile.keywords]}  # what the goal adds for everybody only decides between neighbours
    hits = [norm(wish) in own for wish in wishes(profile) if _names(wish, low) or (norm(wish) in own and told(wish, text))]
    return total + min(0.6, 0.3 * sum(hits)) + min(0.1, 0.05 * (len(hits) - sum(hits)))


DEEPER = 60  # start pages behind which the search looks once more
ROUNDS = ((8, 4.0), (3, 3.5))  # with fewer proven matches than this it is worth so many seconds more, and once again if there is hardly any
_WORTH_A_LOOK = re.compile(
    r"leistung|angebot|service|team|ueber|praxis|kanzlei|anw(?:a|ae)lt|sprach|schwerpunkt|gebiet|behandlung|therapie|sortiment|marken|kurse|"
    r"unterricht|zimmer|ausstattung|speise|menue|karte|info|faq|fragen|about|language|offer|arten\b|formen\b|themen|produkt|spezial|sprechzeit|oeffnungszeit|"
    r"unternehmen|historie|geschichte|qualitaet|zertifi|nachhaltig|standort"
)
_COUNTED = re.compile(r"^\d|\b\d+ (?:Personen|Gäste|Leute|Plätze|Sterne)\b")  # numbers are read off the map or in code; "ISO 9001" is a word
_JOBS = re.compile(
    r"karriere|career|job|stellen|ausbildung|praktik|bewerb|mitarbeit|arbeite|team|student|studier|abschlussarbeit|freiwillig|fsj|bufdi|ehrenamt|ueber"
)
_NO_PAGE = re.compile(r"\.(?:pdf|jpe?g|png|zip|docx?)$|^mailto|^tel|#|datenschutz|privacy|agb\b|warenkorb|cart|login", re.I)


def _promising(page: PageResult, missing: list[str], worth: re.Pattern = _WORTH_A_LOOK) -> list[str]:
    """Links that may lead to what is missing: those that name it, then pages about services and people."""
    found = []
    for url, label in dict.fromkeys(page.links):
        if _NO_PAGE.search(url) or url.rstrip("/") == page.url.rstrip("/") or not leads_to_the_same(url, page.url):
            continue
        words = f"{label} {re.sub(r'[-_/.]+', ' ', url.split('//')[-1].partition('/')[2])}"
        found.append((2 if any(told(w, words) for w in missing) else bool(worth.search(fold(words))), url))
    return [url for value, url in sorted(found, key=lambda x: -x[0]) if value][:3]


def _spread(urls: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """One page of every website first. A second visit to the same one waits for the first, and nobody else should wait with it."""
    visits, order = Counter(), []
    for number, (i, url) in enumerate(urls):
        order.append((visits[host(url)], number, (i, url)))
        visits[host(url)] += 1
    return [x for _, _, x in sorted(order)]


def _each(urls: list[tuple[int, str]], fetcher: Fetcher, seconds: float, enough: float = 1.0) -> Iterator[tuple[int, str, PageResult]]:
    """Every page as soon as it is there, until the time is over. Slow websites are not waited for once the share of 'enough' has answered."""
    pool = ThreadPoolExecutor(max_workers=WORKERS)

    jobs = {pool.submit(first_page, url, fetcher): (i, url) for i, url in _spread(urls)}
    until, open_, late = time.monotonic() + seconds, set(jobs), False
    while open_ and (left := until - time.monotonic()) > 0:
        now, open_ = wait(open_, timeout=min(left, 0.5), return_when=FIRST_COMPLETED)
        for job in now:
            page = job.result() if job.exception() is None else None
            if page and page.ok and page.text:
                yield *jobs[job], page
        if not late and len(open_) <= (1 - enough) * len(jobs):
            until, late = min(until, time.monotonic() + min(3.0, seconds / 6)), True
    pool.shutdown(wait=False, cancel_futures=True)


def skim(
    cands: list[Candidate],
    profile: TargetProfile,
    fetcher: Fetcher,
    seconds: float = SECONDS,
    seen: Callable | None = None,
    until: float | None = None,
) -> tuple[list[Candidate], int, int]:
    """Same candidates, the promising ones first; plus how many start pages were read and how many places show something the user needs.
    until: the moment (time.monotonic) after which nobody looks any deeper."""
    if not (profile.must_have or wishes(profile)):
        return cands, 0, 0
    value = {i: points(profile, c.name, c.raw) if profile.must_have else 0.0 for i, c in enumerate(cands)}  # a name can be proof enough
    shown = 0.8 if any(not is_absence(w) for w in profile.must_have) else 0.3  # one need is on the page, or at least one wish
    sites = [(i, url) for i, c in enumerate(cands) if (url := start_url(c.website))]
    text: dict[int, str] = {}
    pages: dict[int, PageResult] = {}

    def judge(i: int, more: str) -> None:
        text[i] = f"{text.get(i, cands[i].name)}\n{more}"
        value[i] = points(profile, text[i], cands[i].raw)
        if seen:
            seen(cands[i], value[i] >= shown)

    for i, _, page in _each(sites[:MOST], fetcher, seconds, ENOUGH):
        pages[i] = page
        judge(i, page.text)

    # "Farsi" seldom stands on the start page of a practice, but on the page about the team, and "Quereinsteiger" on the one about jobs. If hardly
    # anybody shows what is asked for, these pages are read, and at the same time the start pages of places farther away.
    asked = [w for w in [*profile.must_have, *profile.own_wishes()] if not (is_absence(w) or is_time(w) or _COUNTED.search(w))]
    worth, looked, more = _JOBS if profile.mode == "job_application" else _WORTH_A_LOOK, set(), sites[MOST:]
    for few, patience in ROUNDS if asked else ():
        missing = {i: [w for w in asked if not told(w, text[i])] for i in pages}
        left = until - time.monotonic() if until else patience
        if sum(not m for m in missing.values()) >= few or left < 1:
            break
        closest = sorted((i for i, m in missing.items() if m and i not in looked), key=lambda i: (len(missing[i]), i))[:DEEPER]
        looked |= set(closest)
        links = [(i, url) for i in closest for url in _promising(pages[i], missing[i], worth)]
        both, more = [x for pair in zip_longest(links, more[:MOST]) for x in pair if x], more[MOST:]
        for i, url, page in _each(both, fetcher, min(seconds, patience, left)):
            if i not in pages:
                pages[i] = page
                judge(i, page.text)
            elif any(told(w, page.text) for w in missing.get(i, [])):
                cands[i].raw["_pages"] = [*cands[i].raw.get("_pages", []), url]  # read again when the match is checked
                judge(i, page.text)

    def far(i: int) -> float:  # one more wish on the page does not make up for the whole way to the edge of the area
        return FAR * min((cands[i].distance_km or 0) / max(profile.radius_km, 1), 2.0)

    again = [AGAIN * bool(c.raw.get("_again")) for c in cands]
    order = sorted(range(len(cands)), key=lambda i: (value[i] < 0, far(i) + again[i] - value[i], i))  # what contradicts a need goes last
    return [cands[i] for i in order], len(pages), sum(v >= shown for v in value.values())
