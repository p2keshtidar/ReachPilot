"""Where is a café missing? Looks at a town of five by five kilometres and finds corners that suit a trade and are not taken yet.

Two questions, answered separately and shown separately:
- Does the place suit the trade? A small model has learned from sixteen German towns next to what such businesses usually are
  (scripts/train_spots.py): streets, stops, schools, offices, other shops. It was tested on five towns it had never seen.
- Is there room? The model of Huff (1963) from retail research shares the people around among all competitors by distance.

Everything comes from the open map. Rents, turnover and free rooms are not in there, and the page says so."""

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter

from reachpilot.city import ZOOM, City, SmallCity
from reachpilot.geo import Point

CELL, GRID = 40, 128  # metres, cells per side: 5.1 kilometres
PERSON = 55  # square metres of floor for one person who lives or works there, a rough average


@dataclass(frozen=True)
class Trade:
    name: tuple[str, str]
    one: tuple[str, str]  # "ein weiteres Café"
    kinds: frozenset[str]  # values of the map
    reach: int  # metres people usually walk or ride for it


def _t(de: str, en: str, one: str, kinds: str, reach: int) -> Trade:
    return Trade((de, en), (one, f"another {en.lower()}"), frozenset(kinds.split()), reach)


TRADES: dict[str, Trade] = {
    "cafe": _t("Café", "Café", "ein weiteres Café", "cafe coffee", 350),
    "restaurant": _t("Restaurant", "Restaurant", "ein weiteres Restaurant", "restaurant", 600),
    "imbiss": _t("Imbiss", "Takeaway", "ein weiterer Imbiss", "fast_food", 300),
    "baeckerei": _t("Bäckerei", "Bakery", "eine weitere Bäckerei", "bakery", 350),
    "bar": _t("Bar oder Kneipe", "Bar", "eine weitere Bar", "bar pub", 600),
    "eisdiele": _t("Eisdiele", "Ice cream parlour", "eine weitere Eisdiele", "ice_cream", 600),
    "friseur": _t("Friseur", "Hairdresser", "ein weiterer Friseur", "hairdresser", 500),
    "kosmetik": _t("Kosmetikstudio", "Beauty salon", "ein weiteres Kosmetikstudio", "beauty cosmetics", 700),
    "apotheke": _t("Apotheke", "Pharmacy", "eine weitere Apotheke", "pharmacy", 500),
    "zahnarzt": _t("Zahnarztpraxis", "Dentist", "eine weitere Zahnarztpraxis", "dentist", 900),
    "arzt": _t("Arztpraxis", "Medical practice", "eine weitere Arztpraxis", "doctors", 800),
    "optiker": _t("Optiker", "Optician", "ein weiterer Optiker", "optician", 900),
    "supermarkt": _t("Supermarkt", "Supermarket", "ein weiterer Supermarkt", "supermarket", 500),
    "blumen": _t("Blumenladen", "Florist", "ein weiterer Blumenladen", "florist", 600),
    "buch": _t("Buchhandlung", "Bookshop", "eine weitere Buchhandlung", "books", 1000),
    "mode": _t("Modegeschäft", "Clothes shop", "ein weiteres Modegeschäft", "clothes shoes", 900),
    "fahrrad": _t("Fahrradladen", "Bicycle shop", "ein weiterer Fahrradladen", "bicycle", 1000),
    "yoga": _t("Yogastudio", "Yoga studio", "ein weiteres Yogastudio", "yoga", 900),
    "kita": _t("Kita", "Day care", "eine weitere Kita", "kindergarten", 500),
    "tierarzt": _t("Tierarztpraxis", "Vet", "eine weitere Tierarztpraxis", "veterinary", 1400),
    "waescherei": _t("Wäscherei", "Laundry", "eine weitere Wäscherei", "laundry dry_cleaning", 700),
    "wein": _t("Weinhandlung", "Wine shop", "eine weitere Weinhandlung", "wine", 1000),
}

# What a place can lie next to, and how far that matters. The learned weights belong to these names.
NEARBY: dict[str, tuple[str, int]] = {
    "stop": ("bus_stop tram_stop", 150),
    "station": ("subway subway_entrance station halt", 300),
    "school": ("school", 250),
    "daycare": ("kindergarten", 250),
    "campus": ("university college", 350),
    "office": ("company it lawyer insurance architect consulting government estate_agent advertising_agency tax_advisor research coworking", 150),
    "health": ("doctors dentist pharmacy clinic hospital optician", 150),
    "food": ("restaurant cafe fast_food bar pub ice_cream biergarten", 120),
    "daily": ("supermarket bakery convenience butcher chemist greengrocer kiosk deli", 150),
    "shopping": ("clothes shoes books jewelry gift furniture sports toys department_store mobile_phone electronics interior_decoration", 120),
    "service": ("hairdresser beauty tailor laundry dry_cleaning copyshop travel_agency florist bicycle", 120),
    "culture": ("theatre cinema museum library arts_centre attraction gallery marketplace", 250),
    "green": ("park playground garden", 200),
    "sleep": ("hotel hostel guest_house dormitory", 200),
}
WANTED = frozenset(k for words, _ in NEARBY.values() for k in words.split()) | frozenset(k for t in TRADES.values() for k in t.kinds)
FEATURES = ["people", "people_near", "walk", "main", *NEARBY]
SAID = {  # how a neighbour is named in the explanation
    "stop": ("Haltestelle", "stop"), "station": ("Bahnhof", "station"), "school": ("Schule", "school"), "campus": ("Hochschule", "campus"),
    "office": ("Büro", "office"), "health": ("Praxis", "practice"), "food": ("Lokal", "place to eat"), "daily": ("Laden für den Alltag", "everyday shop"),  # noqa: E501
    "shopping": ("Geschäft", "shop"), "culture": ("Kulturort", "place of culture"), "green": ("Park oder Spielplatz", "park or playground"),
    "sleep": ("Unterkunft", "place to stay"), "daycare": ("Kita", "day care"), "service": ("Dienstleister", "service"),
}  # fmt: skip


@dataclass
class Area:
    """One town on a grid. Row 0 is the north, column 0 the west."""

    centre: Point
    floor: np.ndarray  # square metres of floor per cell
    walk: np.ndarray  # pedestrian streets
    main: np.ndarray  # busy streets
    places: list[tuple[str, float, float, str]]  # kind, column, row, name
    streets: list[tuple[str, float, float]] = field(default_factory=list)

    def raster(self, kinds: set[str] | frozenset[str]) -> np.ndarray:
        out = np.zeros((GRID, GRID))
        for kind, x, y, _ in self.places:
            if kind in kinds:
                out[int(y), int(x)] += 1
        return out

    def point(self, x: float, y: float) -> Point:
        lat = self.centre[0] + (GRID / 2 - y) * CELL / 111320
        return round(lat, 6), round(self.centre[1] + (x - GRID / 2) * CELL / (111320 * math.cos(math.radians(self.centre[0]))), 6)


def load(city: City | SmallCity, centre: Point) -> Area:
    """Puts the squares of the map around the centre onto one grid."""
    n = 2**ZOOM
    lat = math.radians(centre[0])
    cx, cy = (centre[1] + 180) / 360 * n, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n
    side = 40075016.7 * math.cos(lat) / n  # metres of one square
    half = GRID * CELL / 2 / side
    area = Area(centre, *(np.zeros((GRID, GRID)) for _ in range(3)), [])
    wanted = [(x, y) for x in range(int(cx - half), int(cx + half) + 1) for y in range(int(cy - half), int(cy + half) + 1)]
    for x, y, facts in city.facts(wanted):
        to = lambda px, py, x=x, y=y: (((x - cx + px / 4096) * side) / CELL + GRID / 2, ((y - cy + py / 4096) * side) / CELL + GRID / 2)  # noqa: E731
        scale = (side / 4096) ** 2
        for px, py, size, floors in facts["houses"]:
            gx, gy = to(px, py)
            if 0 <= gx < GRID and 0 <= gy < GRID:
                real = size * scale
                area.floor[int(gy), int(gx)] += real * floors * (0.15 if real > 1500 and floors <= 3 else 1)  # halls hold few people
        for grid, spots in ((area.walk, facts["walk"]), (area.main, facts["main"])):
            for px, py in spots:
                gx, gy = to(px, py)
                if 0 <= gx < GRID and 0 <= gy < GRID:
                    grid[int(gy), int(gx)] = 1
        for kind, px, py, name in facts["places"]:
            gx, gy = to(px, py)
            if 0 <= gx < GRID and 0 <= gy < GRID:
                area.places.append((kind, gx, gy, name))
        for name, px, py in facts["names"]:
            gx, gy = to(px, py)
            if 0 <= gx < GRID and 0 <= gy < GRID:
                area.streets.append((name, gx, gy))
    return area


def _around(grid: np.ndarray, metres: float) -> np.ndarray:
    """How much of it lies within a walk of that length, weighted by distance."""
    sigma = metres / CELL
    return gaussian_filter(grid, sigma, mode="constant") * 2 * math.pi * sigma**2


def features(area: Area, trade: Trade) -> np.ndarray:
    """Rows of the grid x columns x FEATURES. The trade itself is left out: the model must not simply find the competitors again."""
    out = [_around(area.floor / PERSON, 350), _around(area.floor / PERSON, 90), _around(area.walk, 60), _around(area.main, 60)]
    out += [_around(area.raster(set(words.split()) - trade.kinds), metres) for words, metres in NEARBY.values()]
    return np.log1p(np.maximum(np.stack(out, axis=-1), 0))


def built(area: Area) -> np.ndarray:
    """Cells with a house in them: nobody opens a shop in the river."""
    return area.floor > 60


@lru_cache(maxsize=1)
def learned() -> dict:
    return json.loads((Path(__file__).parent / "spots.json").read_text(encoding="utf-8"))


def suits(area: Area, key: str) -> np.ndarray:
    """0 to 1: how much the surroundings look like those of the same trade elsewhere."""
    w = learned()["trades"][key]
    x = (features(area, TRADES[key]) - np.array(w["mean"])) / np.array(w["spread"])
    return 1 / (1 + np.exp(-(x @ np.array(w["weights"]) + w["bias"])))


def share(area: Area, trade: Trade, rivals: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Huff: how many people would come to each cell if one more opened there. cells and rivals: (row, column)."""
    step = 3
    people = area.floor[: GRID // step * step, : GRID // step * step].reshape(GRID // step, step, GRID // step, step).sum(axis=(1, 3)) / PERSON
    ys, xs = np.nonzero(people > 1)
    weight, homes = people[ys, xs], np.stack([ys, xs], axis=1) * step + (step - 1) / 2

    def pull(spots: np.ndarray) -> np.ndarray:
        far = np.sqrt(((spots[:, None, :] - homes[None, :, :]) ** 2).sum(-1)) * CELL
        return np.exp(-far / trade.reach)

    taken = sum((pull(part).sum(axis=0) for part in np.array_split(rivals, max(1, len(rivals) // 400))), np.zeros(len(homes))) if len(rivals) else 0
    stay = math.exp(-1.5)  # doing without it
    out = [((mine := pull(part)) / (mine + taken + stay)) @ weight for part in np.array_split(cells, max(1, len(cells) // 800))]
    return np.concatenate(out) if len(cells) else np.zeros(0)


@dataclass
class Spot:
    x: float
    y: float
    point: Point
    score: float
    suit: float  # 0 to 1, compared with the rest of the town
    room: float
    people: int  # within a walk of 500 metres
    visitors: int  # share of the people around, by distance and competitors
    rivals: int  # within 500 metres
    nearest: tuple[str, int] | None  # name and metres
    near: list[tuple[str, int, str]] = field(default_factory=list)  # what is around: name of the feature, how many, one example
    street: str = ""


@dataclass
class Report:
    key: str
    area: Area
    heat: np.ndarray  # 0 to 1 per cell, nan where there is no house
    best: list[Spot]
    rivals: list[tuple[str, Point]]
    typical: int  # visitors an existing business of the town has in the same calculation


def _rank(values: np.ndarray) -> np.ndarray:
    """0 for the weakest, 1 for the strongest."""
    order = np.empty(len(values))
    order[np.argsort(values, kind="stable")] = np.arange(len(values))
    return order / max(len(values) - 1, 1)


class Finder:
    """All numbers of one town and one trade, so that every click on the map can be answered at once."""

    def __init__(self, area: Area, key: str) -> None:
        self.area, self.key, self.trade = area, key, TRADES[key]
        self.rival = [(name, x, y) for kind, x, y, name in area.places if kind in self.trade.kinds]
        self.cells = np.argwhere(built(area))
        self.at = {(int(r), int(c)): i for i, (r, c) in enumerate(self.cells)}
        where = np.array([[y - 0.5, x - 0.5] for _, x, y in self.rival]).reshape(-1, 2)
        self.visitors = share(area, self.trade, where, self.cells)
        self.suit = suits(area, key)[self.cells[:, 0], self.cells[:, 1]]
        self.suit_rank, self.room_rank = _rank(self.suit), _rank(self.visitors)
        self.score = np.sqrt(self.suit_rank * self.room_rank)
        own = [self.at[int(y), int(x)] for _, x, y in self.rival if (int(y), int(x)) in self.at]
        self.typical = int(np.median(self.visitors[own])) if own else 0
        self.crowd = _around(area.floor / PERSON, 250)

    def spot(self, i: int) -> Spot:
        r, c = (int(v) for v in self.cells[i])
        x, y = c + 0.5, r + 0.5
        far = sorted((round(math.hypot(rx - x, ry - y) * CELL), name) for name, rx, ry in self.rival)
        near = []
        for key, (words, metres) in NEARBY.items():
            kinds = set(words.split()) - self.trade.kinds
            hits = sorted((math.hypot(px - x, py - y) * CELL, name) for kind, px, py, name in self.area.places if kind in kinds)
            hits = [h for h in hits if h[0] <= min(metres * 2, 400)]
            names = list(dict.fromkeys(n for _, n in hits if n))
            many = len(names) if key == "stop" else len(hits)  # a stop has a sign on both sides of the street
            if many:
                near.append((key, many, names[0] if names else ""))
        weights = dict(zip(FEATURES, learned()["trades"][self.key]["weights"], strict=True))
        near.sort(key=lambda n: -weights[n[0]])
        return Spot(
            x, y, self.area.point(x, y), round(float(self.score[i]), 3), round(float(self.suit_rank[i]), 2), round(float(self.room_rank[i]), 2),
            int(round(self.crowd[r, c], -2)), int(round(self.visitors[i], -1)), sum(d <= 500 for d, _ in far),
            (far[0][1], far[0][0]) if far else None, [n for n in near if weights[n[0]] > 0][:4], self._street(x, y),
        )  # fmt: skip

    def _street(self, x: float, y: float) -> str:
        near = min(self.area.streets, key=lambda s: math.hypot(s[1] - x, s[2] - y), default=None)
        return near[0] if near and math.hypot(near[1] - x, near[2] - y) * CELL < 150 else ""

    def closest(self, point: Point) -> Spot | None:
        """The house next to a place somebody has clicked on."""
        y = GRID / 2 - (point[0] - self.area.centre[0]) * 111320 / CELL
        x = GRID / 2 + (point[1] - self.area.centre[1]) * 111320 * math.cos(math.radians(self.area.centre[0])) / CELL
        if not len(self.cells):
            return None
        far = np.hypot(self.cells[:, 0] + 0.5 - y, self.cells[:, 1] + 0.5 - x)
        i = int(np.argmin(far))
        return self.spot(i) if far[i] * CELL < 150 else None

    def report(self, many: int = 3, apart: int = 600, distance: int = 130) -> Report:
        """The best corners: not next to each other, and not door to door with a competitor."""
        heat = np.full((GRID, GRID), np.nan)
        heat[self.cells[:, 0], self.cells[:, 1]] = self.score
        best: list[Spot] = []
        for i in np.argsort(-self.score):
            r, c = self.cells[i]
            clear = all(math.hypot(x - c - 0.5, y - r - 0.5) * CELL >= distance for _, x, y in self.rival)
            if clear and all(math.hypot(c + 0.5 - b.x, r + 0.5 - b.y) * CELL >= apart for b in best):
                best.append(self.spot(int(i)))
            if len(best) == many:
                break
        return Report(self.key, self.area, heat, best, [(name, self.area.point(x, y)) for name, x, y in self.rival], self.typical)


def _many(n: int, lang: str) -> str:
    return f"{n:,}".replace(",", "." if lang == "de" else ",")


def explain(spot: Spot, report: Report, lang: str = "de") -> str:
    """Why this corner, in sentences made of the numbers."""
    de, trade = lang == "de", TRADES[report.key]
    name = trade.name[0 if de else 1]
    out = [
        f"Rund {_many(spot.people, lang)} Menschen wohnen oder arbeiten nahebei."
        if de
        else f"About {_many(spot.people, lang)} people live or work close by."
    ]
    if spot.rivals:
        out.append(f"{name}: {spot.rivals} im Umkreis von 500 Metern." if de else f"{name}: {spot.rivals} within 500 metres.")
    else:
        out.append(f"{name}: im Umkreis von 500 Metern noch keins auf der Karte." if de else f"{name}: none on the map within 500 metres.")
    if spot.nearest:
        who = spot.nearest[0] or name
        out.append(f"Am nächsten liegt {who}, {spot.nearest[1]} Meter entfernt." if de else f"The closest is {who}, {spot.nearest[1]} metres away.")
    if spot.near:
        parts = [example if key == "stop" and example else f"{SAID[key][0 if de else 1]} ({n})" for key, n, example in spot.near]
        out.append(("Dazu passt die Umgebung: " if de else "The surroundings suit it: ") + ", ".join(parts) + ".")
    if report.typical and (ratio := spot.visitors / report.typical) >= 1.2:
        times = f"{min(ratio, 9.9):.1f}"
        out.append(
            f"Rechnerisch erreichst du hier {times.replace('.', ',')}-mal so viele Menschen wie der mittlere Mitbewerber der Stadt."
            if de
            else f"By calculation you reach {times} times as many people here as the average competitor of the town."
        )
    return " ".join(out)


def texture(report: Report) -> bytes:
    """The scores as a picture of 128 by 128 bytes. Gaps are filled from the neighbours, so that colours flow instead of ending at every cell."""
    known = ~np.isnan(report.heat)
    values = np.where(known, report.heat, 0)
    weight = gaussian_filter(known.astype(float), 1.2) + 1e-6
    return np.clip(gaussian_filter(values, 1.2) / weight * 255, 0, 255).astype(np.uint8).tobytes()
