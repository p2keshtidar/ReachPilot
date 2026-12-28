"""Real photos of a street, as free as the map: all around from Panoramax, to which everybody can add pictures, otherwise what people have
filmed from cars and bicycles for KartaView. Where nobody has been yet there is Google Street View, which is opened with a link or, with a key
of the user's own, shown inside the page.

The photo services learn which corner of a town is looked at, about two hundred metres wide. They learn neither the house nor what for."""

import json
import math
import re
import statistics
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote

import httpx

from reachpilot.city import ZOOM, City, tile_at
from reachpilot.geo import Point, bearing, km_between
from reachpilot.security import is_public

API, RIDES = "https://api.panoramax.xyz/api/search", "https://api.kartaview.org/2.0/photo/"
MOST_RIDES, PAGE = 5, 150
CELL = 2**17  # corners of about two hundred metres
EDGE = 0.45  # and so much of the neighbours, so that nobody stands in front of a wall at the edge
KEEP_DAYS, MOST_FILES = 14, 400
MOST_BYTES = 12_000_000
NEAR = 60  # metres between a match and the street in front of it
WALKED = {"primary", "secondary", "tertiary", "minor", "service", "trunk", "path", "track", "pedestrian"}
DRIVEN = WALKED - {"path", "track", "service"}  # where the car with the camera goes
KEY = re.compile(r"[\w-]{30,60}")  # what a key of Google looks like
ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|k\d{1,15}")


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
        "ride": str(feature.get("collection") or ""),
        "from": {"small": small},
    }
    if not around and (large := (assets.get("hd") or {}).get("href")):
        out["from"]["large"], out["large"] = large, True
    tiles = ((feature.get("asset_templates") or {}).get("tiles") or {}).get("href", "")
    grid = next(iter(((p.get("tiles:tile_matrix_sets") or {}).get("geovisio") or {}).get("tileMatrix") or []), None)
    if around and grid and "{TileCol}" in tiles:
        out["tiles"] = [int(grid[k]) for k in ("matrixWidth", "matrixHeight", "tileWidth", "tileHeight")]
        out["from"]["tiles"] = tiles
    return out


def _when(photo: dict) -> float:
    try:
        return datetime.fromisoformat(str(photo.get("shotDate"))[:19]).timestamp()
    except ValueError:
        return 0.0


def _ride(found: list[dict], centre: Point) -> list[dict]:
    """The photos of one ride in a corner of the town. Only of somebody who drives or cycles: there the camera looks ahead, on foot it looks
    anywhere. The compass of a phone in a car is often wrong, the way it moves is not."""
    shown = [
        p for p in found if p.get("visibility") == "public" and p.get("autoImgProcessingStatus") == "FINISHED" and p.get("projection") == "PLANE"
    ]
    way = [(p, (float(p["lat"]), float(p["lng"])), _when(p)) for p in sorted(shown, key=lambda p: (_when(p), int(p["sequenceIndex"])))]
    speeds = [km_between(*a, *b) * 1000 / (t - s) for (_, a, s), (_, b, t) in pairwise(way) if 0 < s < t < s + 60]
    if not speeds or statistics.median(speeds) < 5:  # metres per second, 18 km/h
        return []
    moving = way[:1]
    for step in way[1:]:
        if km_between(*moving[-1][1], *step[1]) > 0.003:  # nobody needs ten photos of the same traffic light
            moving.append(step)
    out = []
    for i, (p, at, _) in enumerate(moving):
        before, after = moving[max(0, i - 1)][1], moving[min(i + 1, len(moving) - 1)][1]
        small, large = str(p.get("imageLthUrl") or ""), str(p.get("imageProcUrl") or "")
        if km_between(*centre, *at) > 0.45 or before == after or not small or not str(p.get("id")).isdigit():
            continue
        if at not in (before, after) and abs((bearing(*at, *after) - bearing(*before, *at) + 180) % 360 - 180) > 25:
            continue  # in a bend nobody knows where the camera looked
        out.append(
            {
                "id": f"k{p['id']}",
                "at": [round(at[0], 6), round(at[1], 6)],
                "turn": bearing(*before, *after),
                "round": False,
                "wide": 68,
                "lean": [0, 0],
                "day": str(p["shotDate"])[:10],
                "by": "© Grab and KartaView Contributors",
                "licence": "CC BY-SA 4.0",
                "ride": f"k{p['sequenceId']}",
                "seen": f"https://kartaview.org/details/{int(p['sequenceId'])}/{int(p['sequenceIndex'])}/track-info",
                "large": bool(large),
                "from": {"small": small, "large": large},
            }
        )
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
        return self._kept(f"{x}-{y}.json", lambda: self._free(x, y))

    def more(self, x: int, y: int) -> list[dict]:
        """What has been filmed in this corner from cars and bicycles, for places without a better photo."""
        return self._kept(f"rides-{x}-{y}.json", lambda: self._rides(x, y))

    def _kept(self, name: str, ask: Callable[[], list[dict]]) -> list[dict]:
        file = self.folder / name
        try:
            if time.time() - file.stat().st_mtime < KEEP_DAYS * 86400:
                return json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        found = ask()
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

    def _free(self, x: int, y: int) -> list[dict]:
        (north, west), (south, east) = _corner(x - EDGE, y - EDGE), _corner(x + 1 + EDGE, y + 1 + EDGE)
        with self._lock:  # the service is run by volunteers: one question after the other
            time.sleep(max(0.0, 0.25 - (time.monotonic() - self._last)))
            r = self.client.get(API, params={"bbox": f"{west:.6f},{south:.6f},{east:.6f},{north:.6f}", "limit": 1000}, timeout=20)
            self._last = time.monotonic()
        r.raise_for_status()
        return [p for f in r.json().get("features", []) if (p := _photo(f))]

    def _rides(self, x: int, y: int) -> list[dict]:
        centre = _corner(x + 0.5, y + 0.5)

        def ask(**what) -> list[dict]:
            r = self.client.get(RIDES, params=what | {"itemsPerPage": PAGE}, timeout=20)
            r.raise_for_status()
            return (r.json().get("result") or {}).get("data") or []

        near = ask(lat=f"{centre[0]:.5f}", lng=f"{centre[1]:.5f}", radius=190)  # one photo of every ride that came past
        newest = sorted(near, key=_when, reverse=True)[:MOST_RIDES]
        with ThreadPoolExecutor(3) as pool:
            pages = pool.map(lambda p: ask(sequenceId=int(p["sequenceId"]), page=int(p["sequenceIndex"]) // PAGE + 1), newest)
            return [photo for page in pages for photo in _ride(page, centre)]

    def picture(self, x: int, y: int, number: str, part: str) -> tuple[bytes, str]:
        """The small or the large picture, or one tile 'column_row' of it. Only what the list of this corner names is ever fetched."""
        photo = next((p for p in (self.more if number.startswith("k") else self.photos)(x, y) if p["id"] == number), None)
        if not photo:
            raise KeyError(number)
        url = photo["from"]["small"]
        if part == "large":
            url = photo["from"]["large"]
        elif part != "small":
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
