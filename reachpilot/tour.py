"""A round of visits: in which order, how far, and who is open on arrival. Counted here, no map service learns the way."""

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from xml.sax.saxutils import escape

from reachpilot.geo import Point, at_town, km_between
from reachpilot.hours import Week, is_open

WAYS = {"walk": 4.5, "bike": 14.0, "car": 28.0}  # km per hour in town, with lights and looking for a place to park
DETOUR = 1.3  # streets are longer than a straight line
SHUT = 45  # minutes of detour that are worth it to find somebody there


@dataclass
class Stop:
    id: int
    name: str
    point: Point
    week: Week | None = None
    km: float = 0.0  # from the stop before
    at: datetime | None = None
    open: bool | None = None


@dataclass
class Tour:
    stops: list[Stop]
    km: float
    minutes: int
    begin: datetime
    end: datetime
    way: str
    dots: list[tuple[float, float]] = field(default_factory=list)  # start first, then the stops, for the drawing

    @property
    def shut(self) -> int:
        return sum(s.open is False for s in self.stops)


def _minutes(a: Point, b: Point, way: str) -> float:
    return km_between(*a, *b) * DETOUR / WAYS[way] * 60


def _cost(start: Point, order: list[Stop], begin: datetime, way: str, stay: int) -> float:
    """Minutes on the way there and back, and a price for every closed door."""
    at, here, cost = begin, start, 0.0
    for s in order:
        leg = _minutes(here, s.point, way)
        at += timedelta(minutes=leg)
        cost += leg + (SHUT if is_open(s.week, at) is False else 0)
        at, here = at + timedelta(minutes=stay), s.point
    return cost + _minutes(here, start, way)


def order_of(start: Point, stops: list[Stop], begin: datetime, way: str, stay: int) -> list[Stop]:
    """Always to the nearest one first, then turned round and moved as long as that saves time."""
    left, order, here = list(stops), [], start
    while left:
        near = min(left, key=lambda s: km_between(*here, *s.point))
        left.remove(near)
        order.append(near)
        here = near.point
    best = _cost(start, order, begin, way, stay)
    better = True
    while better:
        better = False
        for i in range(len(order)):
            for j in range(len(order)):
                if i == j:
                    continue
                turned = order[: min(i, j)] + order[min(i, j) : max(i, j) + 1][::-1] + order[max(i, j) + 1 :]
                moved = order[:i] + order[i + 1 :]
                moved.insert(j, order[i])
                for other in (turned, moved):
                    if (cost := _cost(start, other, begin, way, stay)) < best - 0.01:
                        order, best, better = other, cost, True
    return order


def plan(start: Point, stops: list[Stop], begin: datetime, way: str = "bike", stay: int = 10) -> Tour:
    order, here, at, total = order_of(start, stops, begin, way, stay), start, begin, 0.0
    for s in order:
        s.km = km_between(*here, *s.point) * DETOUR
        at += timedelta(minutes=_minutes(here, s.point, way))
        s.at, s.open = at, is_open(s.week, at)
        total += s.km
        at, here = at + timedelta(minutes=stay), s.point
    total += km_between(*here, *start) * DETOUR
    at += timedelta(minutes=_minutes(here, start, way))
    tour = Tour(order, round(total, 1), round((at - begin).total_seconds() / 60), begin, at, way)
    tour.dots = drawn([start, *(s.point for s in order)])
    return tour


def drawn(points: list[Point], size: int = 360, edge: int = 26) -> list[tuple[float, float]]:
    """Positions on paper, north is up. Two businesses in one house are pushed apart so that both numbers can be read."""
    middle = math.cos(math.radians(points[0][0]))
    xs, ys = [p[1] * middle for p in points], [-p[0] for p in points]
    wide = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
    scale = (size - 2 * edge) / wide
    x0, y0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    dots = [[size / 2 + (x - x0) * scale, size / 2 + (y - y0) * scale] for x, y in zip(xs, ys, strict=True)]
    for _ in range(60):
        for i, a in enumerate(dots):
            for j, b in enumerate(dots[:i]):
                far = math.hypot(a[0] - b[0], a[1] - b[1])
                if far < 25:
                    dx, dy = ((a[0] - b[0]) / far, (a[1] - b[1]) / far) if far > 0.01 else (math.cos(i + j), math.sin(i + j))
                    push = (25 - far) / 2
                    a[0], a[1], b[0], b[1] = a[0] + dx * push, a[1] + dy * push, b[0] - dx * push, b[1] - dy * push
        for d in dots:
            d[0], d[1] = min(max(d[0], 14), size - 14), min(max(d[1], 14), size - 14)
    return [(round(x, 1), round(y, 1)) for x, y in dots]


def _away(point: Point, km: float, deg: float) -> Point:
    turn = math.radians(deg)
    lat = point[0] + math.degrees(km * math.cos(turn) / 6371)
    return lat, point[1] + math.degrees(km * math.sin(turn) / 6371) / math.cos(math.radians((lat + point[0]) / 2))


def centre_of(place: dict) -> Point | None:
    """The searched town, counted back from the distance and direction of a match."""
    if place.get("km") is None or place.get("deg") is None:
        return None
    return _away((place["lat"], place["lon"]), place["km"], place["deg"] + 180) if "lat" in place else at_town(place.get("from", ""))


def point_of(place: dict) -> Point | None:
    if "lat" in place:
        return place["lat"], place["lon"]
    town = centre_of(place)
    return _away(town, place["km"], place["deg"]) if town else None


def gpx(tour: Tour, title: str) -> str:
    """For apps that show the way on the phone."""
    points = "".join(
        f'<wpt lat="{s.point[0]:.6f}" lon="{s.point[1]:.6f}"><name>{i}. {escape(s.name)}</name></wpt>\n' for i, s in enumerate(tour.stops, 1)
    )
    way = "".join(f'<rtept lat="{s.point[0]:.6f}" lon="{s.point[1]:.6f}"><name>{escape(s.name)}</name></rtept>\n' for s in tour.stops)
    head = '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="ReachPilot" xmlns="http://www.topografix.com/GPX/1/1">\n'
    return f"{head}{points}<rte><name>{escape(title)}</name>\n{way}</rte>\n</gpx>\n"
