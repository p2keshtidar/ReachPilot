"""Which websites belong to many places at once? Writes reachpilot/shared.txt from the file with all places.

python scripts/build_shared.py [data/places.db]

A town, a chain and a portal give every place one page, and the page next to it is about somebody else. Some services give everybody an address of
their own instead ("sole.eatbu.com"): a line with *. in front.

© OpenStreetMap contributors, ODbL."""

import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

from reachpilot.web.site import folder, host, registrable_domain

MANY = 10  # different pages, or different addresses below one name
TARGET = Path(__file__).resolve().parents[1] / "reachpilot/shared.txt"
HEAD = """# Websites with a page for each of many places (towns, chains, portals), and with *. services that give everybody an address of their own.
# Made by scripts/build_shared.py from OpenStreetMap, © OpenStreetMap contributors, ODbL. Do not edit by hand.
"""


def main() -> None:
    file = Path(sys.argv[1] if len(sys.argv) > 1 else "data/places.db")
    pages, addresses = defaultdict(set), defaultdict(set)
    with sqlite3.connect(f"file:{file}?mode=ro", uri=True) as db:
        for (raw,) in db.execute("SELECT tags FROM place"):
            if "website" not in raw:
                continue
            tags = json.loads(raw)
            url = re.split(r"[;\s]+", (tags.get("website") or tags.get("contact:website") or "").strip())[0]
            try:
                name = host(url)
                page = folder(url if "://" in url else f"http://{url}")
            except ValueError:  # "http://[...]"
                continue
            if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", name):
                continue
            addresses[registrable_domain(name)].add(name)
            if page:
                pages[name].add(f"{page}?{url.partition('?')[2]}")
    shared = [h for h, found in pages.items() if len(found) >= MANY] + [f"*.{d}" for d, found in addresses.items() if len(found) >= MANY]
    TARGET.write_text(HEAD + "\n".join(sorted(shared)) + "\n", encoding="utf-8")
    print(f"{len(shared)} websites in {TARGET} ({TARGET.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()
