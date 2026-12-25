"""Who could be interested in an offer or a concern, where these people are, and what moves them.

audiences.txt describes the audiences, what each of them looks for in its own words. The offer is compared with these needs by its meaning
(the small embedding model on this computer) and by its letters. Nothing is invented about anybody: the reason shown is the need that came
closest, and how many places there are nearby is counted on the map."""

import re
from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np
from pydantic import BaseModel, Field

from reachpilot.concepts import BY_ID, Text
from reachpilot.embed import Embedder, HashEmbedder
from reachpilot.intent import clean

ASK, TELL = "task: search result | query: ", "title: none | text: "
_FILE = Path(__file__).parent / "audiences.txt"


class Audience(BaseModel):
    id: str
    name: Text
    side: str  # people | firms
    needs: list[str]
    places: list[str]
    online: list[str]
    spots: tuple[list[str], list[str]]
    when: Text
    moves: Text
    avoid: Text
    you: str
    hooks: list[str]
    goal: str


class Found(BaseModel):
    audience: Audience
    why: list[str] = Field(default_factory=list)  # the needs that come closest to the offer
    fit: float = 0.0  # 0 to 1, among the audiences shown


def _pair(value: str) -> Text:
    german, _, english = value.partition(" | ")
    return german.strip(), english.strip()


def load(text: str) -> list[Audience]:
    out = []
    for block in re.split(r"(?m)^(?==\s)", text)[1:]:
        first, *lines = [x for x in block.splitlines() if x.strip() and not x.startswith("#")]
        name, german, english = (x.strip() for x in first.lstrip("= ").split("|"))
        try:
            a = dict(x.split("=", 1) for x in lines)
            spots = _pair(a["spots"])
            out.append(
                Audience(
                    id=name,
                    name=(german, english),
                    side=a["side"],
                    needs=[x.strip() for x in a["needs"].split(";")],
                    places=[x.strip() for x in a["places"].split(",")],
                    online=[x.strip() for x in a["online"].split(",")],
                    spots=([x.strip() for x in spots[0].split(",")], [x.strip() for x in spots[1].split(",")]),
                    when=_pair(a["when"]),
                    moves=_pair(a["moves"]),
                    avoid=_pair(a["avoid"]),
                    you=a["you"],
                    hooks=[x.strip() for x in a["hook"].split("/")],
                    goal=a["goal"].strip(),
                )
            )
            BY_ID[out[-1].goal]
        except (KeyError, ValueError) as e:
            raise ValueError(f"audiences.txt, {name!r}: {e}") from e
    return out


@lru_cache(maxsize=1)
def audiences() -> tuple[Audience, ...]:
    return tuple(load(_FILE.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _needs() -> tuple[list[int], list[str]]:
    """Every need with the number of its audience. The name of the audience is a need of its own: 'Software für Handwerker'."""
    owner, texts = [], []
    for i, a in enumerate(audiences()):
        for need in [a.name[0], *a.needs]:
            owner.append(i)
            texts.append(need)
    return owner, texts


class Finder:
    def __init__(self, embedder: Embedder | None) -> None:
        self.embedder, self._told = embedder, None
        self.letters = HashEmbedder(2048)
        self._spelled = self.letters.embed([clean(t) for t in _needs()[1]])

    def _meant(self, text: str) -> np.ndarray | None:
        if self.embedder is None:
            return None
        try:
            if self._told is None:
                told = self.embedder.embed([TELL + t for t in _needs()[1]])
                self._told = told
            return self._told @ self.embedder.embed([ASK + text])[0]
        except (httpx.HTTPError, ValueError, KeyError):
            return None

    def points(self, text: str) -> np.ndarray:
        """One value per need."""
        letters = self._spelled @ self.letters.embed([clean(text)])[0]
        meant = self._meant(text)
        return letters if meant is None else meant + 0.35 * letters

    def find(self, text: str, most: int = 5) -> list[Found]:
        owner, needs = _needs()
        value = self.points(text)
        ranked = []
        for i, a in enumerate(audiences()):
            own = sorted(((float(value[k]), needs[k]) for k, o in enumerate(owner) if o == i), reverse=True)
            ranked.append((own[0][0] + 0.25 * float(np.mean([v for v, _ in own[1:4]])), a, own))
        ranked.sort(key=lambda x: -x[0])
        top, low = ranked[0][0], float(np.median([x[0] for x in ranked]))
        out = []
        for points, a, own in ranked[:most]:
            fit = (points - low) / max(top - low, 1e-6)
            if len(out) > 1 and fit < 0.5:
                break
            why = [need for v, need in own[:4] if need != a.name[0] and v > own[0][0] - 0.12][:2]
            out.append(Found(audience=a, why=why, fit=round(fit, 2)))
        return out
