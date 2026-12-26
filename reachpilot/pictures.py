"""What a form looks like: the little picture on every answer, the picture above the questions that fits the search, and ready answers for
questions somebody would otherwise have to type. All of it stands in pictures.txt, worlds.txt and ready.txt; nothing here changes what is searched."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from reachpilot.choices import Choice

HELLO = {  # nobody recognises a language by a flag, but everybody by its hello
    "Deutsch": "Hallo", "Englisch": "Hello", "Türkisch": "Merhaba", "Arabisch": "مرحبا", "Russisch": "Привет", "Persisch": "سلام",
    "Polnisch": "Cześć", "Ukrainisch": "Привіт", "Französisch": "Salut", "Spanisch": "Hola", "Italienisch": "Ciao",
    "Rumänisch": "Bună", "Griechisch": "Γεια",
    "Schwedisch": "Hej", "Vietnamesisch": "Chào", "Portugiesisch": "Olá", "Chinesisch": "你好", "Japanisch": "こんにちは",
    "Niederländisch": "Hoi", "Kroatisch": "Bok",
}  # fmt: skip
# what the controls show
EXTRA = ("person-walking", "bicycle", "automobile", "high-speed-train", "bust-in-silhouette", "spiral-calendar", "check-mark")
_TASTY = ("Küche", "Essen", "Gericht")


def _patterns(text: str) -> list[tuple[int, str, str, str]]:
    """(how much a word is worth, word, how it is compared, picture), the best first."""
    out = []
    for line in text.splitlines():
        if not line.strip() or line[0] == "#":
            continue
        name, _, words = line.partition(":")
        for word in filter(None, (w.strip() for w in words.split(";"))):
            bare = word.strip("*")
            how = {(False, False): "is", (False, True): "begins", (True, False): "ends", (True, True): "has"}[word[0] == "*", word[-1] == "*"]
            out.append((len(bare) + 100 * (how == "is"), bare, how, name.strip()))
    return sorted(out, key=lambda p: -p[0])


PATTERNS = _patterns((Path(__file__).parent / "pictures.txt").read_text(encoding="utf-8"))


def _fits(word: str, bare: str, how: str) -> bool:
    return {"is": word == bare, "begins": word.startswith(bare), "ends": word.endswith(bare), "has": bare in word}[how]


@lru_cache(maxsize=5000)
def _of(word: str) -> str:
    return next((name for _, bare, how, name in PATTERNS if _fits(word.lower(), bare, how)), "")


def hello(choice: Choice, question: str) -> str:
    """'Merhaba' for Turkish, if the question is about a language and not about a kitchen."""
    return "" if any(w in question for w in _TASTY) or choice.word.endswith("Restaurant") else HELLO.get(choice.label, "")


def picture(choice: Choice, question: str = "") -> str:
    """The name of the picture in static/pictures.svg, or nothing."""
    if hello(choice, question):
        return "-"
    return _of(choice.label) or _of(choice.word)


@dataclass
class World:
    """One of the drawings in templates/_worlds.html, and where answers lie in it."""

    name: str
    goals: list[str] = field(default_factory=list)
    spots: list[tuple[int, int]] = field(default_factory=list)  # percent from the left and from the top
    own: dict[str, tuple[int, int]] = field(default_factory=dict)  # an answer with a place of its own; "dach*" for all that begin like this

    def places(self, choices: tuple[Choice, ...]) -> dict[str, tuple[int, int]]:
        """What is looked for -> where it lies, for the answers that have a place of their own."""
        out = {}
        for c in choices:
            low = c.label.lower()
            at = self.own.get(low) or next((xy for word, xy in self.own.items() if word[-1] == "*" and low.startswith(word[:-1])), None)
            if at:
                out[c.word] = at
        return out


def _worlds(text: str) -> dict[str, World]:
    out: dict[str, World] = {}
    for line in text.splitlines():
        if not line.strip() or line[0] == "#":
            continue
        if line[0] == "[":
            world = out.setdefault(line.strip("[] "), World(line.strip("[] ")))
            continue
        key, _, rest = line.partition(":")
        items = [x.strip() for x in rest.split(",") if x.strip()]
        if key == "goals":
            world.goals += items
        elif key == "spots":
            world.spots += [(int(x), int(y)) for x, y in map(str.split, items)]
        else:
            x, y = key.split()
            world.own |= {word.lower(): (int(x), int(y)) for word in items}
    return out


WORLDS = _worlds((Path(__file__).parent / "worlds.txt").read_text(encoding="utf-8"))


@lru_cache(maxsize=1000)
def world_of(concept: str) -> World:
    """The picture for a goal, by the longest beginning of its address. Searches from before the goals existed get the street."""
    name = concept.split("-", 1)[-1]  # without the door
    fitting = [(len(g), w.name) for w in WORLDS.values() for g in w.goals if name.startswith(g)]
    return WORLDS[max(fitting)[1] if fitting else "street"]


@dataclass(frozen=True)
class Ready:
    many: bool  # several of them can be true at once
    date: bool  # a day from the calendar answers it as well
    answers: tuple[tuple[str, str], ...]  # German, which goes into the message, and English for the button


def _ready(text: str) -> list[tuple[re.Pattern, Ready]]:
    out = []
    for line in text.splitlines():
        if line.strip() and line[0] != "#":
            words, how, *answers = (x.strip() for x in line.rsplit(" |", 2))
            pairs = tuple(tuple(x.strip() for x in a.split(" = ", 1)) for a in answers[0].split(";") if a.strip())
            out.append((re.compile(words, re.IGNORECASE), Ready("many" in how, "date" in how, pairs)))
    return out


READY = _ready((Path(__file__).parent / "ready.txt").read_text(encoding="utf-8"))


@lru_cache(maxsize=1000)
def ready_for(question: str) -> tuple[Ready, ...]:
    return tuple(r for words, r in READY if words.search(question))
