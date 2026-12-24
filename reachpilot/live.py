"""What a running search is doing right now, for the moving radar on the page. Kept in memory only and forgotten after a while."""

import threading
import time
import zlib

from reachpilot.sources.base import Candidate

FOUND, READ, NAMES, CHOSEN, FITS, OUT = "found", "read", "names", "chosen", "fits", "out"
KEEP = 300.0


class Board:
    def __init__(self, campaign_id: int) -> None:
        self.campaign_id, self.started, self.version = campaign_id, time.monotonic(), 0
        self.place, self.radius, self.true_direction = "", 25.0, True
        self._dots: dict[str, dict] = {}
        self._lock = threading.Lock()

    def found(self, cands: list[Candidate], place: str, radius: float) -> None:
        """Everything the sources returned. Job postings carry a distance but no direction: their town decides where they are drawn."""
        with self._lock:
            self.place, self.radius = place, float(radius) or 25.0
            for c in cands:
                spot = c.raw.get("_place") or {}
                self.true_direction = self.true_direction and "deg" in spot
                town = zlib.crc32(c.city.encode()) % 360 + zlib.crc32(c.source_url.encode()) % 40
                km = c.distance_km if c.distance_km is not None else self.radius * 0.6
                self._dots.setdefault(c.source_url, {"state": FOUND, "km": km, "deg": spot.get("deg", town % 360), "name": c.name})
            self.version += 1

    def mark(self, cand: Candidate, state: str, **more) -> None:
        with self._lock:
            dot = self._dots.get(cand.source_url)
            if dot:
                dot.update(state=state, **more)
                self.version += 1

    def view(self) -> dict:
        with self._lock:
            dots = [{"k": i} | d for i, d in enumerate(self._dots.values())]
        return {
            "version": self.version,
            "place": self.place,
            "radius": self.radius,
            "true_direction": self.true_direction,
            "seconds": round(time.monotonic() - self.started, 1),
            "dots": dots,
        }


class Boards:
    def __init__(self) -> None:
        self._all: dict[int, Board] = {}

    def start(self, campaign_id: int) -> Board:
        now = time.monotonic()
        self._all = {k: b for k, b in self._all.items() if now - b.started < KEEP}
        self._all[campaign_id] = Board(campaign_id)
        return self._all[campaign_id]

    def get(self, campaign_id: int) -> Board | None:
        return self._all.get(campaign_id)
