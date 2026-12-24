"""Who understands everyday sentences best: word search, the small model of the app, or a language model?

    python scripts/evaluate_goals.py                      word search and small model, takes two seconds
    python scripts/evaluate_goals.py --llm                also the model from .env, a few seconds per sentence
    python scripts/evaluate_goals.py --file eval/goals_llama.tsv
    python scripts/evaluate_goals.py --write new.tsv      let the language model write new test sentences

eval/goals.tsv was written by hand before the training sentences in reachpilot/phrases.txt. eval/goals_llama.tsv comes from Llama 3.1,
which has never seen phrases.txt."""

import argparse
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.concepts import TREE
from reachpilot.embed import fold
from reachpilot.intent import GOALS, MICRO, find_goals, model
from reachpilot.llm import make_llm
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.settings import get_settings

ROOT = Path(__file__).resolve().parents[1]
SIDES = {"person": "Privatperson", "company": "Firma", "group": "Verein"}
NAMES = {f"{SIDES[c.who]}: {c.goal[0]}": goal for goal, c in GOALS.items()}

Rows = list[tuple[str, set[str]]]


class Pick(BaseModel):
    need: str = Field(description="German, 3 to 8 words: what has to happen so that the wish comes true.")
    goals: list[Literal[tuple(NAMES)]] = Field(description="Three different goals, best first.", json_schema_extra={"minItems": 3, "maxItems": 3})


SYSTEM = """People describe a wish or a problem in everyday words. Choose from the list of goals the ones that solve it.
"ich, mein" is usually a Privatperson; a business, shop, product or staff is a Firma; a choir, club, school, kindergarten or
citizens' group is a Verein. Choose what they want in the end, not a word that happens to look similar.

Goals:
""" + "\n".join(f"- {name} ({', '.join([m.micro[0] for m in MICRO[goal]] + GOALS[goal].words)})" for name, goal in NAMES.items())


class Sentences(BaseModel):
    sentences: list[str] = Field(json_schema_extra={"minItems": 3, "maxItems": 3})


def load(file: Path, part: str = "") -> Rows:
    rows = [x.split("\t") for x in file.read_text(encoding="utf-8").splitlines() if x and x[0] != "#"]
    return [(row[0], set(row[1].split("|"))) for row in rows if part in ("", row[2])]


def by_words(text: str) -> list[str]:
    typed = [w for w in re.findall(r"[a-z0-9]+", fold(text)) if len(w) > 3]
    ranked = []
    for number, goal in enumerate(GOALS):
        inside = [x for x in TREE if x.id.startswith(goal)]
        words = set(re.findall(r"[a-z0-9]+", fold(" ".join(" ".join([*x.words, *x.goal, *x.micro]) for x in inside))))
        score = sum(3 if w in words else 2 if any(x.startswith(w) for x in words) else 0 for w in typed)
        if score:
            ranked.append((-score, number, goal))
    return [goal for _, _, goal in sorted(ranked)[:3]]


def by_llm(llm: LLMProvider) -> Callable[[str], list[str]]:
    def ask(text: str) -> list[str]:
        try:
            return [NAMES[n] for n in dict.fromkeys(llm.complete(SYSTEM, f"Text: {text}", Pick).goals)][:3]
        except LLMError:
            return []

    return ask


def measure(name: str, rows: Rows, find: Callable[[str], list[str]], show: bool) -> str:
    start = time.perf_counter()
    answers = [find(text) for text, _ in rows]
    each = (time.perf_counter() - start) / len(rows)
    first = sum(bool(a) and a[0] in ok for (_, ok), a in zip(rows, answers, strict=True)) / len(rows)
    three = sum(bool(ok & set(a)) for (_, ok), a in zip(rows, answers, strict=True)) / len(rows)
    if show:
        for (text, ok), a in zip(rows, answers, strict=True):
            if not a or a[0] not in ok:
                print(f"  {name}: {text} -> {a[:1]} instead of {sorted(ok)}")
    return (
        f"| {name} | {first:.0%} | {three:.0%} | {each:.1f} s |" if each > 0.05 else f"| {name} | {first:.0%} | {three:.0%} | {each * 1000:.0f} ms |"
    )


STYLES = (
    "Describe the situation in one sentence, 5 to 14 words.",
    "Complain about the problem like a tired person telling a friend, 6 to 16 words. Do not name the solution.",
    "Type hastily: 3 to 7 words, no full sentence, like in a search field.",
)


def write(llm: LLMProvider, file: Path) -> None:
    """Six sentences per goal. The model may not use the words of the goal itself, otherwise the test would be too easy."""
    lines = ["# written by a language model with scripts/evaluate_goals.py --write, labels not checked"]
    for goal, c in GOALS.items():
        details = ", ".join(m.micro[0] for m in MICRO[goal]) or "-"
        for style in STYLES[1:]:
            system = f"You write German sentences the way ordinary people type them into a search field. {style}"
            user = (
                f"The person is a {SIDES[c.who]} ({c.area[0]}). Hidden goal: {c.goal[0]} (e.g. {details}).\n"
                f"Write 3 different sentences that this person might type. Do not use the words of the goal: {c.goal[0]}."
            )
            try:
                found = llm.complete(system, user, Sentences).sentences
            except LLMError:
                continue
            lines += [f"{' '.join(s.split())}\t{goal}\ttest" for s in found if 2 <= len(s.split()) <= 20]
        print(goal, flush=True)
        file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--file", type=Path, default=ROOT / "eval/goals.tsv")
    p.add_argument("--llm", action="store_true")
    p.add_argument("--write", type=Path, help="write new test sentences to this file")
    p.add_argument("--part", default="", help="dev or test")
    p.add_argument("--show", action="store_true", help="print every mistake")
    a = p.parse_args()
    settings = get_settings()
    if a.write:
        write(make_llm(settings), a.write)
        return
    rows = load(a.file, a.part)
    model()  # learning is not part of the time per sentence
    ways: dict[str, Callable[[str], list[str]]] = {"Word search": by_words, "Small model": lambda t: [h.id.split("--")[0] for h in find_goals(t)]}
    if a.llm:
        names = {"ollama": settings.ollama_model, "anthropic": settings.anthropic_model, "openai": settings.openai_model}
        ways[names.get(settings.llm, settings.llm)] = by_llm(make_llm(settings))
    lines = [measure(name, rows, find, a.show) for name, find in ways.items()]
    print(f"{len(rows)} sentences from {a.file.name} {a.part}\n")
    print("| Method | First answer right | Right one among three | Time per sentence |\n|---|---|---|---|")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
