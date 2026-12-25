"""The real town in three dimensions: houses with their heights, streets, water and parks from OpenStreetMap, one square at a time.

The squares ("vector tiles") come from OpenFreeMap, free and without a key. They are read here without a library and passed on in the smallest
form the page can draw. The tile server learns which squares are wanted, not what for: neither the search nor the matches are sent."""

import gzip
import json
import math
import struct
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from reachpilot.geo import Point

ZOOM = 14  # the level at which the houses are complete
SOURCE = "https://tiles.openfreemap.org/planet"
KEEP_DAYS, MOST_FILES = 60, 900
UNKNOWN = (5.0, 6.0)  # heights that stand for "nobody has measured it"
WIDTH = {"motorway": 16, "trunk": 14, "primary": 12, "secondary": 10, "tertiary": 8, "minor": 6, "service": 4, "track": 3, "path": 2, "rail": 3}
GREEN = {"wood": 2, "grass": 1, "park": 1, "farmland": 3, "cemetery": 1, "pitch": 1, "stadium": 1, "sand": 3}


def tile_at(point: Point) -> tuple[int, int]:
    n = 2**ZOOM
    lat = math.radians(point[0])
    return int((point[1] + 180) / 360 * n), int((1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n)


# --- reading a vector tile (https://github.com/mapbox/vector-tile-spec) ----------------------------------------------------------------------


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def _fields(data: bytes) -> Iterator[tuple[int, int | bytes]]:
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        kind = key & 7
        if kind == 0:
            value, at = _varint(data, at)
        elif kind == 2:
            size, at = _varint(data, at)
            value, at = data[at : at + size], at + size
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            value, at = data[at : at + size], at + size
        else:
            raise ValueError("no vector tile")
        yield key >> 3, value


def _packed(data: bytes) -> list[int]:
    out, at = [], 0
    while at < len(data):
        value, at = _varint(data, at)
        out.append(value)
    return out


def _signed(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def _value(data: bytes) -> str | float | int | bool:
    for field, v in _fields(data):
        if field == 1:
            return v.decode("utf-8", "replace")
        if field == 2:
            return struct.unpack("<f", v)[0]
        if field == 3:
            return struct.unpack("<d", v)[0]
        if field == 6:
            return _signed(v)
        return bool(v) if field == 7 else v
    return ""


def _lines(commands: list[int]) -> list[list[int]]:
    """Moves and strokes of the pen as lists x, y, x, y ..."""
    out: list[list[int]] = []
    x = y = at = 0
    while at < len(commands):
        order, times = commands[at] & 7, commands[at] >> 3
        at += 1
        if order == 7:
            continue
        for _ in range(times):
            x, y, at = x + _signed(commands[at]), y + _signed(commands[at + 1]), at + 2
            if order == 1:
                out.append([])
            out[-1] += (x, y)
    return out


def layers(data: bytes) -> dict[str, list[tuple[int, dict, list[list[int]]]]]:
    """Name of the layer -> (kind of geometry, properties, lines)."""
    out: dict[str, list] = {}
    for field, raw in _fields(data):
        if field != 3:
            continue
        name, keys, values, features = "", [], [], []
        for f, v in _fields(raw):
            if f == 1:
                name = v.decode()
            elif f == 2:
                features.append(v)
            elif f == 3:
                keys.append(v.decode())
            elif f == 4:
                values.append(_value(v))
        rows = []
        for feature in features:
            kind, tags, pen = 0, [], []
            for f, v in _fields(feature):
                if f == 2:
                    tags = _packed(v)
                elif f == 3:
                    kind = v
                elif f == 4:
                    pen = _packed(v)
            rows.append((kind, {keys[a]: values[b] for a, b in zip(tags[::2], tags[1::2], strict=False)}, _lines(pen)))
        out.setdefault(name, []).extend(rows)
    return out


def _area(ring: list[int]) -> float:
    return sum(ring[i] * ring[(i + 3) % len(ring)] - ring[(i + 2) % len(ring)] * ring[i + 1] for i in range(0, len(ring), 2)) / 2


def _polygons(rings: list[list[int]]) -> list[list[list[int]]]:
    """An outer ring turns one way, its courtyards the other."""
    out: list[list[list[int]]] = []
    for ring in rings:
        if len(ring) < 6:
            continue
        if _area(ring) > 0 or not out:
            out.append([ring])
        else:
            out[-1].append(ring)
    return out


def _belongs(ring: list[int]) -> bool:
    """A house on the edge lies in two squares. The one with its middle draws it. If it is cut off at the margin, both do: neither has it whole."""
    x, y = ring[::2], ring[1::2]
    if min(x) < -60 or min(y) < -60 or max(x) > 4156 or max(y) > 4156:
        return True
    return 0 <= (min(x) + max(x)) / 2 < 4096 and 0 <= (min(y) + max(y)) / 2 < 4096


def _raise(houses: list) -> None:
    """The map does not know every height; the tiles say 5 metres then. A guess from the houses around it and the size is closer to the truth."""
    known: dict[tuple[int, int], list[float]] = {}
    cell = lambda ring: (ring[0] // 256, ring[1] // 256)  # noqa: E731  about 100 metres
    for tall, low, rings in houses:
        if low == 0 and tall not in UNKNOWN and tall > 5:
            known.setdefault(cell(rings[0]), []).append(tall)
    for house in houses:
        tall, low, rings = house
        if low or tall not in UNKNOWN:
            continue
        size = abs(_area(rings[0])) * 0.36  # square metres, near 50 degrees north
        cx, cy = cell(rings[0])
        near = sorted(h for dx in (-1, 0, 1) for dy in (-1, 0, 1) for h in known.get((cx + dx, cy + dy), []))
        usual = near[len(near) // 2] if len(near) >= 3 else 9.0
        house[0] = 3.2 if size < 45 else 5.0 if size < 90 else round(min(usual, 16.0 if size < 900 else 11.0), 1)


def drawing(data: bytes) -> dict:
    """Only what the page draws, in the coordinates of the square (0 to 4096, y to the south). A house is [height, floor above ground, rings]."""
    found = layers(data)
    houses, streets, water, green = [], [], [], []
    for kind, p, rings in found.get("building", []):
        if kind == 3 and not p.get("hide_3d"):
            tall, low = float(p.get("render_height") or 6), float(p.get("render_min_height") or 0)
            houses += [[round(min(tall, 400), 1), round(low, 1), rings_] for rings_ in _polygons(rings) if _belongs(rings_[0])]
    _raise(houses)
    for kind, p, lines in found.get("transportation", []):
        wide = WIDTH.get(str(p.get("class")))
        if kind == 2 and wide and p.get("brunnel") != "tunnel":
            streets += [[wide, 1 if p.get("class") == "rail" else 0, line] for line in lines if len(line) >= 4]
    for kind, p, rings in found.get("water", []):
        if kind == 3 and p.get("brunnel") != "tunnel":
            water += _polygons(rings)
    for name in ("landcover", "landuse", "park"):
        for kind, p, rings in found.get(name, []):
            sort = GREEN.get(str(p.get("class")), 1 if name == "park" else 0)
            if kind == 3 and sort:
                green += [[sort, rings_] for rings_ in _polygons(rings)]
    names = []
    for _, p, lines in found.get("transportation_name", []):
        for line in lines if p.get("name") and p.get("class") not in ("rail", "transit", "path", "ferry") else []:
            i = len(line) // 4 * 2  # the middle of the line, and the direction it runs in there
            i = min(i, len(line) - 4) if len(line) >= 4 else 0
            if len(line) >= 4 and 0 <= line[i] < 4096 and 0 <= line[i + 1] < 4096:
                names.append([str(p["name"]), *line[i : i + 2], WIDTH.get(str(p.get("class")), 6)])
    return {"houses": houses, "streets": streets, "water": water, "green": green, "names": names}


def facts(data: bytes, wanted: frozenset[str]) -> dict:
    """What spots.py counts with: [x, y, size, floors] of every house, corners of streets, and the shops, stops and schools with their names."""
    found = layers(data)
    inside = lambda x, y: 0 <= x < 4096 and 0 <= y < 4096  # noqa: E731  what reaches over the edge belongs to the next square
    houses, walk, main, places = [], [], [], []
    for kind, p, rings in found.get("building", []):
        for polygon in _polygons(rings) if kind == 3 else []:
            ring = polygon[0]
            x, y = sum(ring[::2]) * 2 // len(ring), sum(ring[1::2]) * 2 // len(ring)
            if inside(x, y):
                size = abs(_area(ring)) - sum(abs(_area(yard)) for yard in polygon[1:])
                houses.append([x, y, round(size), max(1, round(float(p.get("render_height") or 6) / 3.2))])
    for kind, p, lines in found.get("transportation", []):
        sort = str(p.get("class"))
        to = main if sort in ("primary", "secondary", "tertiary") else walk if p.get("subclass") == "pedestrian" else None
        for line in lines if kind == 2 and to is not None else []:
            for i in range(0, len(line) - 2, 2):  # a point every 40 metres
                ax, ay, bx, by = line[i : i + 4]
                steps = max(1, int(math.hypot(bx - ax, by - ay) / 100))
                to += [[x, y] for k in range(steps) if inside(x := ax + (bx - ax) * k // steps, y := ay + (by - ay) * k // steps)]
    for _, p, points in found.get("poi", []):
        if p.get("subclass") in wanted and points and inside(*points[0][:2]):
            places.append([p["subclass"], *points[0][:2], str(p.get("name") or "")])
    names = [
        [str(p["name"]), *line[i : i + 2]]
        for _, p, lines in found.get("transportation_name", [])
        for line in lines
        for i in range(0, len(line), 6)
        if p.get("name") and p.get("class") not in ("rail", "transit") and inside(*line[i : i + 2])
    ]
    return {"houses": houses, "walk": walk, "main": main, "places": places, "names": names}


class SmallCity:
    """The middle of one town from files, for the demo that needs no network."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.only = [f.name.removesuffix(".json.gz") for f in sorted(folder.glob("*.json.gz"))]

    def square(self, x: int, y: int) -> bytes:
        if f"{x}-{y}" not in self.only:
            raise ValueError("not in the demo")
        return gzip.decompress((self.folder / f"{x}-{y}.json.gz").read_bytes())

    def facts(self, squares: list[tuple[int, int]]) -> Iterator[tuple[int, int, dict]]:
        kept = json.loads(gzip.decompress((self.folder / "spots.gz").read_bytes()))
        for x, y in squares:
            if f"{x}-{y}" in kept:
                yield x, y, kept[f"{x}-{y}"]


class City:
    """Squares from the tile server, kept on the disk: a second flight over the same town needs no network."""

    def __init__(self, client: httpx.Client, folder: Path) -> None:
        self.client, self.folder = client, folder
        self._address, self._asked = "", 0.0
        self._lock = threading.Lock()

    def _where(self) -> str:
        with self._lock:  # the address contains the date of the map and changes every week
            if not self._address or time.time() - self._asked > 86400:
                r = self.client.get(SOURCE, timeout=10)
                r.raise_for_status()
                self._address, self._asked = r.json()["tiles"][0], time.time()
            return self._address

    def square(self, x: int, y: int) -> bytes:
        """The drawing of one square as JSON."""
        return self._made(f"town4-{x}-{y}.json", x, y, drawing)

    def facts(self, squares: list[tuple[int, int]]) -> Iterator[tuple[int, int, dict]]:
        """Houses, streets and places of several squares, loaded side by side."""
        from reachpilot.spots import WANTED

        with ThreadPoolExecutor(6) as pool:
            made = pool.map(lambda s: self._made(f"spot2-{s[0]}-{s[1]}.json", *s, lambda data: facts(data, WANTED)), squares)
            for (x, y), raw in zip(squares, made, strict=True):
                yield x, y, json.loads(raw)

    def _made(self, name: str, x: int, y: int, make: Callable[[bytes], dict]) -> bytes:
        file = self.folder / name
        try:
            if time.time() - file.stat().st_mtime < KEEP_DAYS * 86400:
                return file.read_bytes()
        except OSError:
            pass
        r = self.client.get(self._where().format(z=ZOOM, x=x, y=y), timeout=15)
        if r.status_code not in (204, 404):  # those are the open sea
            r.raise_for_status()
        out = json.dumps(make(r.content if r.status_code == 200 else b""), separators=(",", ":"), ensure_ascii=False).encode()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = file.with_suffix(f".{threading.get_ident()}.part")
            part.write_bytes(out)
            part.replace(file)
            for old in sorted(self.folder.glob("*.json"), key=lambda f: -f.stat().st_mtime)[MOST_FILES:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass  # drawn all the same, only not kept
        return out
