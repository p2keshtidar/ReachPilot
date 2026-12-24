"""The real town in three dimensions: houses with their heights, streets, water and parks from OpenStreetMap, one square at a time.

The squares ("vector tiles") come from OpenFreeMap, free and without a key. They are read here without a library and passed on in the smallest
form the page can draw. The tile server learns which squares are wanted, not what for: neither the search nor the matches are sent."""

import gzip
import json
import math
import struct
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx

from reachpilot.geo import Point

ZOOM = 14  # the level at which the houses are complete
SOURCE = "https://tiles.openfreemap.org/planet"
KEEP_DAYS, MOST_FILES = 60, 900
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


def drawing(data: bytes) -> dict:
    """Only what the page draws, in the coordinates of the square (0 to 4096, y to the south). A house is [height, floor above ground, rings]."""
    found = layers(data)
    houses, streets, water, green = [], [], [], []
    for kind, p, rings in found.get("building", []):
        if kind == 3 and not p.get("hide_3d"):
            tall, low = float(p.get("render_height") or 6), float(p.get("render_min_height") or 0)
            houses += [[round(min(tall, 400), 1), round(low, 1), rings_] for rings_ in _polygons(rings) if all(0 <= v <= 4096 for v in rings_[0][:2])]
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
    return {"houses": houses, "streets": streets, "water": water, "green": green}


class SmallCity:
    """The middle of one town from files, for the demo that needs no network."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.only = [f.name.removesuffix(".json.gz") for f in sorted(folder.glob("*.json.gz"))]

    def square(self, x: int, y: int) -> bytes:
        if f"{x}-{y}" not in self.only:
            raise ValueError("not in the demo")
        return gzip.decompress((self.folder / f"{x}-{y}.json.gz").read_bytes())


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
        file = self.folder / f"{ZOOM}-{x}-{y}.json"
        try:
            if time.time() - file.stat().st_mtime < KEEP_DAYS * 86400:
                return file.read_bytes()
        except OSError:
            pass
        r = self.client.get(self._where().format(z=ZOOM, x=x, y=y), timeout=15)
        if r.status_code == 204 or r.status_code == 404:  # the open sea
            out = b'{"houses":[],"streets":[],"water":[],"green":[]}'
        else:
            r.raise_for_status()
            out = json.dumps(drawing(r.content), separators=(",", ":")).encode()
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
