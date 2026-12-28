"""Several people search at the same time. A few searches run side by side, the others wait, and whoever has none running comes first."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager


class Busy(RuntimeError):
    pass


class Turns:
    def __init__(self, places: int = 3, waiting: int = 6) -> None:
        self.places, self.waiting = places, waiting  # side by side, and in the queue per user
        self._change = threading.Condition()
        self._running: list[str] = []
        self._queue: list[tuple[str, object]] = []
        self._served: dict[str, int] = {}  # whose turn was when: the one who waited longest for a turn goes first
        self._count = 0

    def _next(self) -> object | None:
        if len(self._running) >= self.places or not self._queue:
            return None
        return min(enumerate(self._queue), key=lambda x: (self._running.count(x[1][0]), self._served.get(x[1][0], 0), x[0]))[1][1]

    @contextmanager
    def turn(self, who: str, wait: Callable[[int], None] = lambda ahead: None) -> Iterator[None]:
        """wait: told once how many are ahead, if it does not start at once."""
        me = object()
        with self._change:
            if sum(key == who for key, _ in self._queue) >= self.waiting:
                raise Busy("Bei dir warten schon viele Suchen. Bitte warte, bis sie fertig sind.")
            self._queue.append((who, me))
            ahead = len(self._queue) - 1 + len(self._running)
            late = self._next() is not me
        try:
            if late:
                wait(ahead)
            with self._change:
                self._change.wait_for(lambda: self._next() is me)
                self._queue.remove((who, me))
                self._running.append(who)
                self._count += 1
                self._served[who] = self._count
                self._change.notify_all()
        except BaseException:
            with self._change:
                if (who, me) in self._queue:
                    self._queue.remove((who, me))
                self._change.notify_all()
            raise
        try:
            yield
        finally:
            with self._change:
                self._running.remove(who)
                self._change.notify_all()
