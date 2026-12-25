"""Many candidates, little reading time: the start pages of up to 90 organisations are skimmed in code, all at once.

There are 200 lawyers around Bonn, and the ones nearby are not the ones for tenancy law. Whoever names what the user needs is read
first; whoever shows what the user does not want goes last. No model is involved, so this takes seconds instead of minutes."""

import re
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from reachpilot.agent.fit import FILLER, by_code, is_absence, norm
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate
from reachpilot.web.fetcher import Fetcher, start_url

MOST = 160
WORKERS = 24
FAR = 0.5  # what a match at the edge of the area loses; a need counts 1, a wish 0.3
SECONDS = 25.0  # slow websites are not waited for
ENOUGH = 0.85  # once this share has answered, the rest gets three more seconds


def _names(criterion: str, body: str) -> bool:
    """All words that matter in the criterion are on the page, by their stem."""
    stems = [w[:7] for w in norm(criterion).split() if len(w) > 3 and w not in FILLER]
    return bool(stems) and all(re.search(rf"\b{re.escape(s)}", body) for s in stems)


def wishes(profile: TargetProfile) -> list[str]:
    """Not required, but good to find. Search words count for requests only: a customer does not mention the seller's product."""
    words = profile.keywords if profile.mode == "inquiry" else []
    known = {norm(x) for x in [*profile.industries, *profile.regions, *profile.must_have]}
    return [w for w in dict.fromkeys([*profile.nice_to_have, *words]) if norm(w) not in known]


def points(profile: TargetProfile, text: str) -> float:
    """+1 for every need the page names, less for wishes, -1 for whatever contradicts a need."""
    low, total = norm(text), 0.0
    for criterion in profile.must_have:
        found = by_code(criterion, text)
        if found and found["verdict"] != "unknown":
            total += 1.0 if found["verdict"] == "yes" else -1.0
        elif not is_absence(criterion) and _names(criterion, low):
            total += 0.8
    return total + sum(0.3 for wish in wishes(profile) if _names(wish, low))


def skim(
    cands: list[Candidate], profile: TargetProfile, fetcher: Fetcher, seconds: float = SECONDS, seen: Callable | None = None
) -> tuple[list[Candidate], int, int]:
    """Same candidates, the promising ones first; plus how many pages were read and how many named something the user needs."""
    if not (profile.must_have or wishes(profile)):
        return cands, 0, 0
    head, rest = cands[:MOST], cands[MOST:]
    pool = ThreadPoolExecutor(max_workers=WORKERS)
    jobs = {pool.submit(fetcher.get, url): i for i, c in enumerate(head) if (url := start_url(c.website))}
    value, read = dict.fromkeys(range(len(head)), 0.0), 0
    until = time.monotonic() + seconds
    open_, late = set(jobs), False
    while open_ and (left := until - time.monotonic()) > 0:
        now, open_ = wait(open_, timeout=min(left, 0.5), return_when=FIRST_COMPLETED)
        for job in now:
            page = job.result() if job.exception() is None else None
            if page and page.ok and page.text:
                read += 1
                value[jobs[job]] = points(profile, page.text)
                if seen:
                    seen(head[jobs[job]], value[jobs[job]] > 0)
        if not late and len(open_) <= (1 - ENOUGH) * len(jobs):
            until, late = min(until, time.monotonic() + min(3.0, seconds / 6)), True
    pool.shutdown(wait=False, cancel_futures=True)

    def far(i: int) -> float:  # one more wish on the page does not make up for the whole way to the edge of the area
        return FAR * min((head[i].distance_km or 0) / max(profile.radius_km, 1), 1.0)

    order = sorted(range(len(head)), key=lambda i: (far(i) - value[i], i))
    good = sum(v > 0 for v in value.values())
    return [head[i] for i in order if value[i] >= 0] + rest + [head[i] for i in order if value[i] < 0], read, good
