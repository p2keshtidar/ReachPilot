"""Makes the file with all places of an area, so that no public map server is needed.

pip install osmium
python scripts/build_places.py germany-latest.osm.pbf        (extract from https://download.geofabrik.de, updated every day)

Germany takes about four minutes and 9 GB of memory.

© OpenStreetMap contributors, ODbL. Matches shown to others need this line."""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from reachpilot.sources.own_map import KEYS, worth_keeping, write

TOWNS = {"city": 100_000, "town": 10_000, "suburb": 5_000, "village": 500, "hamlet": 50}  # people, where the map does not say


def read(file: str, towns: list) -> object:
    import osmium

    kinds = osmium.filter.KeyFilter(*KEYS, "healthcare:speciality", "place")
    named = osmium.filter.KeyFilter("name")
    letters = {"n": "node", "w": "way", "a": "relation"}  # hospitals and schools with several buildings are areas made of several outlines
    for o in osmium.FileProcessor(file).with_areas(named, kinds).with_filter(named).with_filter(kinds):
        tags, letter, number = dict(o.tags), o.type_str(), o.id
        if letter == "n":
            lat, lon = o.location.lat, o.location.lon
        elif letter == "r" or (letter == "a" and o.from_way()):  # comes a second time as an area, or came already as a way
            continue
        else:  # the middle of the outline
            line = o.nodes if letter == "w" else [n for ring in o.outer_rings() for n in ring]
            points = [n.location for n in line if n.location.valid()]
            if not points:
                continue
            lats, lons = [p.lat for p in points], [p.lon for p in points]
            lat, lon = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
            number = o.id if letter == "w" else o.orig_id()
        if letter == "n" and tags.get("place") in TOWNS:
            people = tags.get("population", "").replace(".", "").replace(" ", "")
            towns.append((tags["name"], lat, lon, int(people) if people.isdigit() else TOWNS[tags["place"]]))
        if worth_keeping(tags):
            yield letters[letter], number, round(lat, 6), round(lon, 6), tags


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    source, target = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else "data/places.db")
    start, towns = time.time(), []
    day = datetime.fromtimestamp(Path(source).stat().st_mtime, UTC).date().isoformat()
    many = write(target, read(source, towns), towns, day)
    print(f"{many} places and {len(towns)} towns in {target} ({target.stat().st_size / 1e6:.0f} MB, {time.time() - start:.0f} s)")


if __name__ == "__main__":
    main()
