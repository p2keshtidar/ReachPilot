"""How well a company profile is filled from a website, measured on winners of public contracts.

The official notices name company, postal code and website, so nothing has to be labelled by hand. Reads about 100 websites, a few pages each.
python scripts/evaluate_firms.py [how many] [folder with open/open.db]"""

import random
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from reachpilot.dedupe import registrable_domain
from reachpilot.firm import read_firm
from reachpilot.homepage import PORTALS, split_name
from reachpilot.web.fetcher import Fetcher


def main() -> None:
    many = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    db = sqlite3.connect(f"file:{Path(sys.argv[2] if len(sys.argv) > 2 else 'data/user')}/open/open.db?mode=ro", uri=True)
    small = "url like '%.%' and size in ('micro','small','medium')"
    rows = db.execute(f"select distinct name, postcode, city, url from award where {small}").fetchall()
    sites = {registrable_domain(r[3]): r for r in rows if registrable_domain(r[3]) not in PORTALS}
    chosen = random.Random(7).sample(sorted(sites), min(many, len(sites)))
    fetcher = Fetcher(httpx.Client(), "ReachPilot", delay_s=1, check_address=True)

    def read(host: str) -> tuple:
        start = time.time()
        try:
            return sites[host], read_firm(host, fetcher), time.time() - start
        except Exception as e:
            return sites[host], str(e), time.time() - start

    with ThreadPoolExecutor(max_workers=12) as pool:
        done = list(pool.map(read, chosen))
    read_ = [(row, f, s) for row, f, s in done if not isinstance(f, str)]
    core = lambda name: split_name(name)[0].replace(" ", "")  # noqa: E731
    name = [core(row[0]) in core(f.firm) or core(f.firm) in core(row[0]) for row, f, _ in read_]
    code = [f.postcode == row[1] for row, f, _ in read_]
    print(f"{len(read_)} of {len(done)} websites could be read, median {sorted(s for *_, s in done)[len(done) // 2]:.1f} s")
    reach = [(key, [bool(getattr(f, key)) for _, f, _ in read_]) for key in ("phone", "email")]
    for label, hits in (("name", name), ("postal code", code), *reach):
        print(f"{label}: {sum(hits)} of {len(hits)}")
    offers = [len(f.offers) for _, f, _ in read_]
    print(f"offers: {sum(map(bool, offers))} of {len(offers)}, on average {sum(offers) / max(len(offers), 1):.1f}")
    print("\nname or postal code differ (official | website):")
    for (row, f, _), n, c in zip(read_, name, code, strict=True):
        if not (n and c):
            print(f"  {row[0]} {row[1]} {row[2]} | {f.firm} {f.postcode} {f.city} | {row[3]}")


if __name__ == "__main__":
    main()
