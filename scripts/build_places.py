"""Makes the file with all places of an area, so that no public map server is needed.

pip install osmium
python scripts/build_places.py germany-latest.osm.pbf        (extract from https://download.geofabrik.de, updated every day)

© OpenStreetMap contributors, ODbL. Matches shown to others need this line."""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from reachpilot.sources.own_map import KEYS, worth_keeping, write

TOWNS = ("city", "town", "village", "suburb", "hamlet")


def read(file: str, towns: list) -> object:
    import osmium

    kinds = osmium.filter.KeyFilter(*KEYS, "healthcare:speciality", "place")
    letters = {"n": "node", "w": "way", "r": "relation"}
    for o in osmium.FileProcessor(file).with_locations().with_filter(osmium.filter.KeyFilter("name")).with_filter(kinds):
        tags, letter = dict(o.tags), o.type_str()
        if letter == "n":
            lat, lon = o.location.lat, o.location.lon
        elif letter == "w":  # the middle of the outline
            points = [n.location for n in o.nodes if n.location.valid()]
            if not points:
                continue
            lats, lons = [p.lat for p in points], [p.lon for p in points]
            lat, lon = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
        else:  # few places are relations, and their middle would need a second pass
            continue
        if letter == "n" and tags.get("place") in TOWNS:
            people = tags.get("population", "").replace(".", "").replace(" ", "")
            towns.append((tags["name"], lat, lon, int(people) if people.isdigit() else 0))
        if worth_keeping(tags):
            yield letters[letter], o.id, round(lat, 6), round(lon, 6), tags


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
