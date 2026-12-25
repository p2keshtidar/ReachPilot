"""Who comes first at the language model. A graphics card answers one question after the other, and improving five letters takes a minute.

Work that nobody waits for runs inside `behind()`. As soon as somebody asks something, it lets go of the model and starts its answer again later."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

_mine = threading.local()


@contextmanager
def behind() -> Iterator[None]:
    """Everything this thread asks can wait."""
    before, _mine.patient = getattr(_mine, "patient", False), True
    try:
        yield
    finally:
        _mine.patient = before


def patient() -> bool:
    return getattr(_mine, "patient", False)


class Queue:
    """Counts the questions somebody is waiting for."""

    def __init__(self) -> None:
        self._change, self._first = threading.Condition(), 0
        self.behind = threading.Lock()  # one patient question at a time: the model answers in the order of arrival, and a row of them blocks it

    @contextmanager
    def first(self) -> Iterator[None]:
        with self._change:
            self._first += 1
        try:
            yield
        finally:
            with self._change:
                self._first -= 1
                self._change.notify_all()

    def busy(self) -> bool:
        return self._first > 0

    def wait(self, seconds: float = 600) -> None:
        with self._change:
            self._change.wait_for(lambda: self._first == 0, timeout=seconds)
