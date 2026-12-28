"""Real photos of a street, all around, as free as the map: Panoramax, to which everybody can add pictures. Where nobody has been yet there is
Google Street View, which is opened with a link or, with a key of the user's own, shown inside the page.

The photo service learns which corner of a town is looked at, about two hundred metres wide. It learns neither the house nor what for."""

import json
import math
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from reachpilot.city import ZOOM, City, tile_at
from reachpilot.geo import Point, bearing
from reachpilot.security import is_public

API = "https://api.panoramax.xyz/api/search"
CELL = 2**17  # corners of about two hundred metres
EDGE = 0.45  # and so much of the neighbours, so that nobody stands in front of a wall at the edge
KEEP_DAYS, MOST_FILES = 14, 400
MOST_BYTES = 12_000_000
NEAR = 60  # metres between a match and the street in front of it
WALKED = {"primary", "secondary", "tertiary", "minor", "service", "trunk", "path", "track", "pedestrian"}
DRIVEN = WALKED - {"path", "track", "service"}  # where the car with the camera goes
KEY = re.compile(r"[\w-]{30,60}")  # what a key of Google looks like
ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def cell_at(point: Point) -> tuple[int, int]:
    lat = math.radians(point[0])
    return int((point[1] + 180) / 360 * CELL), int((1 - math.asinh(math.tan(lat)) / math.pi) / 2 * CELL)


def _corner(x: float, y: float) -> Point:
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / CELL)))), x / CELL * 360 - 180


def _photo(feature: dict) -> dict | None:
    """What the page needs of a picture, and in 'from' where it lies."""
    p, assets = feature.get("properties") or {}, feature.get("assets") or {}
    lens = p.get("pers:interior_orientation") or {}
    lon, lat = (feature.get("geometry") or {}).get("coordinates", (None, None))[:2]
    small, turn = (assets.get("sd") or {}).get("href", ""), p.get("view:azimuth")
    if lat is None or turn is None or not small or not ID.fullmatch(str(feature.get("id"))):
        return None  # a picture that does not know where it looks to cannot be walked through
    wide, around = lens.get("field_of_view"), lens.get("field_of_view") == 360
    out = {
        "id": feature["id"],
        "at": [round(lat, 6), round(lon, 6)],
        "turn": turn,
        "round": around,
        "wide": 360 if around else max(20, min(int(wide), 170)) if wide else 68,
        "lean": [round(float(p.get(k) or 0), 1) for k in ("pers:pitch", "pers:roll")],
        "day": str(p.get("datetimetz") or p.get("datetime") or "")[:10],
        "by": next((x["name"] for x in feature.get("providers") or [] if x.get("name")), ""),
        "licence": str(p.get("license") or "").replace("CC-BY", "CC BY").replace("SA-", "SA ").replace("BY-4", "BY 4"),
        "from": {"small": small},
    }
    tiles = ((feature.get("asset_templates") or {}).get("tiles") or {}).get("href", "")
    grid = next(iter(((p.get("tiles:tile_matrix_sets") or {}).get("geovisio") or {}).get("tileMatrix") or []), None)
    if around and grid and "{TileCol}" in tiles:
        out["tiles"] = [int(grid[k]) for k in ("matrixWidth", "matrixHeight", "tileWidth", "tileHeight")]
        out["from"]["tiles"] = tiles
    return out


def in_front(data: bytes) -> list[list[int]]:
    """The streets of a map square as [driven, x, y, x, y ...], for the small map and the question which one a house stands on."""
    from reachpilot.city import layers

    out = []
    for kind, p, lines in layers(data).get("transportation", []):
        sort = "pedestrian" if p.get("subclass") == "pedestrian" else str(p.get("class"))
        if kind == 2 and sort in WALKED and p.get("brunnel") != "tunnel":
            out += [[int(sort in DRIVEN), *line] for line in lines if len(line) >= 4]
    return out


def nearest_on(streets: list[list[int]], x: float, y: float, most: float) -> tuple[float, float] | None:
    """The nearest point on a street, in the units of the square. A street for cars wins over a footpath that is only a little nearer."""
    best, at = most, None
    for driven, *line in streets:
        for i in range(0, len(line) - 3, 2):
            ax, ay, bx, by = line[i : i + 4]
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
            px, py = ax + t * dx, ay + t * dy
            far = math.hypot(x - px, y - py) * (1 if driven else 1.6)
            if far < best:
                best, at = far, (px, py)
    return at


class Street:
    def __init__(self, client: httpx.Client, folder: Path, city: City) -> None:
        self.client, self.folder, self.city = client, folder, city
        self._lock, self._last = threading.Lock(), 0.0

    def photos(self, x: int, y: int) -> list[dict]:
        """All pictures of a corner of the town, with the places they come from."""
        file = self.folder / f"{x}-{y}.json"
        try:
            if time.time() - file.stat().st_mtime < KEEP_DAYS * 86400:
                return json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        (north, west), (south, east) = _corner(x - EDGE, y - EDGE), _corner(x + 1 + EDGE, y + 1 + EDGE)
        with self._lock:  # the service is run by volunteers: one question after the other
            time.sleep(max(0.0, 0.25 - (time.monotonic() - self._last)))
            r = self.client.get(API, params={"bbox": f"{west:.6f},{south:.6f},{east:.6f},{north:.6f}", "limit": 1000}, timeout=20)
            self._last = time.monotonic()
        r.raise_for_status()
        found = [p for f in r.json().get("features", []) if (p := _photo(f))]
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = file.with_suffix(f".{threading.get_ident()}.part")
            part.write_text(json.dumps(found, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
            part.replace(file)
            for old in sorted(self.folder.glob("*.json"), key=lambda f: -f.stat().st_mtime)[MOST_FILES:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass  # shown all the same, only not kept
        return found

    def picture(self, x: int, y: int, number: str, part: str) -> tuple[bytes, str]:
        """The small picture, or one tile 'column_row' of the large one. Only what the list of this corner names is ever fetched."""
        photo = next((p for p in self.photos(x, y) if p["id"] == number), None)
        if not photo:
            raise KeyError(number)
        url = photo["from"]["small"]
        if part != "small":
            column, row = (int(n) for n in part.split("_"))
            columns, rows, *_ = photo["tiles"]
            if not (0 <= column < columns and 0 <= row < rows):
                raise KeyError(part)
            url = photo["from"]["tiles"].replace("{TileCol}", str(column)).replace("{TileRow}", str(row))
        if not url.startswith("https://") or not is_public(url):
            raise ValueError(url)
        r = self.client.get(url, timeout=25, follow_redirects=True)
        r.raise_for_status()
        kind = r.headers.get("content-type", "").split(";")[0]
        if not kind.startswith("image/") or len(r.content) > MOST_BYTES:
            raise ValueError(kind)
        return r.content, kind

    def lines(self, x: int, y: int) -> bytes:
        """The streets of a map square as JSON."""
        return self.city.made(f"front-{x}-{y}.json", x, y, in_front)

    def front(self, point: Point) -> tuple[Point, int] | None:
        """Where on the street somebody stands in front of a house, and which way to look at it."""
        tx, ty = tile_at(point)
        n, lat = 2**ZOOM, math.radians(point[0])
        x = ((point[1] + 180) / 360 * n - tx) * 4096
        y = ((1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n - ty) * 4096
        try:
            streets = json.loads(self.lines(tx, ty))
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            return None
        metre = 4096 / (40075016.7 * math.cos(lat) / n)
        at = nearest_on(streets, x, y, NEAR * metre)
        if not at:
            return None
        stand = (
            math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (ty + at[1] / 4096) / n)))),
            (tx + at[0] / 4096) / n * 360 - 180,
        )
        return (round(stand[0], 6), round(stand[1], 6)), bearing(*stand, *point)


def google(at: Point, turn: int | None, key: str = "", lang: str = "de") -> str:
    """The official address of Street View: a link needs no key and costs nothing, the window inside a page needs one and costs nothing either."""
    place = quote(f"{at[0]:.6f},{at[1]:.6f}")
    look = f"&heading={turn}&pitch=0&fov=80" if turn is not None else ""
    if key:
        return f"https://www.google.com/maps/embed/v1/streetview?key={quote(key)}&location={place}{look}&language={lang}"
    return f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={place}{look}"
