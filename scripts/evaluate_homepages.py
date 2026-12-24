"""How often is the website of a company found from its name and town alone, and how often is it the wrong one?

    python scripts/evaluate_homepages.py [folder with open.db] [how many]

The open data name a website for some companies. For those the answer is hidden from the finder and compared afterwards, so nobody has to
judge by hand. The same website under another address (falk.de and falk-elektro.de) counts as wrong unless one leads to the other."""

import random
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from reachpilot.dedupe import registrable_domain
from reachpilot.homepage import PORTALS, find_homepage
from reachpilot.settings import get_settings
from reachpilot.sources.open_data import nice_name, town
from reachpilot.web.fetcher import Fetcher, start_url

SECONDS = 15


def sample(folder: Path, many: int) -> list[tuple[str, str, str, str]]:
    db = sqlite3.connect(folder / "open.db")
    ask = "select distinct name, city, url, postcode from {} where url != '' and {}"
    rows = db.execute(ask.format("project", "country = 'DE' and sme = 1 and kind = 'PRC'")).fetchall()
    rows += db.execute(ask.format("award", "size in ('micro', 'small', 'medium')")).fetchall()
    rows = [(nice_name(n), town(c), u, p) for n, c, u, p in rows if registrable_domain(u) and registrable_domain(u) not in PORTALS and "." in u]
    once = {r[0]: r for r in rows}
    return random.Random(7).sample(sorted(once.values()), min(many, len(once)))


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(get_settings().data_dir) / "open"
    fetcher = Fetcher(httpx.Client(timeout=8), "ReachPilot/0.1 (evaluation)", 0.5, check_address=True)

    def leads_to(url: str) -> str:
        page = fetcher.get(start_url(url), 6)
        return registrable_domain(page.url) if page.ok else registrable_domain(url)

    def one(row: tuple[str, str, str, str]) -> tuple[str, str, str, float]:
        start = time.monotonic()
        found = find_homepage(row[0], row[1], fetcher, code=row[3], enough=lambda: time.monotonic() - start > SECONDS)
        took = time.monotonic() - start
        if not found:
            return row[0], row[2], "", took
        same = registrable_domain(found) in (registrable_domain(row[2]), leads_to(row[2])) or leads_to(found) == leads_to(row[2])
        return row[0], row[2], f"{'right' if same else 'WRONG'} {found}", took

    rows = sample(folder, int(sys.argv[2]) if len(sys.argv) > 2 else 120)
    with ThreadPoolExecutor(12) as pool:
        out = list(pool.map(one, rows))
    right, wrong = sum(r[2].startswith("right") for r in out), sum(r[2].startswith("WRONG") for r in out)
    for name, known, found, _ in out:
        if not found.startswith("right"):
            print(f"{name} | known {known} | {found or 'nothing found'}")
    times = sorted(r[3] for r in out)
    print(f"\n{len(out)} companies: {right} right, {wrong} wrong, {len(out) - right - wrong} nothing found; median {times[len(times) // 2]:.1f} s")


if __name__ == "__main__":
    main()
