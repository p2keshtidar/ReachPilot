"""A second opinion on the goal of a sentence. The small model (intent.py) answers at once; only when it is unsure, the local
language model reads the list of goals too. Each alone finds about 70 % of unseen sentences, both together 80 % (docs/eval.md)."""

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.intent import GOALS, MICRO, Hit, find_goals, micro_goal
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.meaning import Meaning

SIDES = {"person": "Privatperson", "company": "Firma", "group": "Verein"}
NAMES = {f"{SIDES[c.who]}: {c.goal[0]}": goal for goal, c in GOALS.items()}


class Pick(BaseModel):
    need: str = Field(description="German, 3 to 8 words: what has to happen so that the wish comes true.")
    goals: list[Literal[tuple(NAMES)]] = Field(description="Three different goals, best first.", json_schema_extra={"minItems": 3, "maxItems": 3})


SYSTEM = """People describe a wish or a problem in everyday words. Choose from the list of goals the ones that solve it.
"ich, mein" is usually a Privatperson; a business, shop, product or staff is a Firma; a choir, club, school, kindergarten or
citizens' group is a Verein. Choose what they want in the end, not a word that happens to look similar.

Goals:
""" + "\n".join(f"- {name} ({', '.join([m.micro[0] for m in MICRO[goal]] + GOALS[goal].words)})" for name, goal in NAMES.items())


def ask(text: str, llm: LLMProvider) -> list[str]:
    """Up to three goals, best first. The model can only answer with goals that exist."""
    try:
        return [NAMES[n] for n in dict.fromkeys(llm.complete(SYSTEM, f"Text: {text.strip()}", Pick).goals)][:3]
    except LLMError:
        return []


def together(small: list[str], large: list[str]) -> list[str]:
    """What both name comes first, then the favourite of the language model, then the rest."""
    both = [goal for goal in large if goal in small]
    return list(dict.fromkeys([*both, *large[:1], *small, *large]))


class SecondOpinion:
    def __init__(self, llm: LLMProvider, meaning: Meaning | None = None) -> None:
        self.meaning = meaning
        self.ask = lru_cache(maxsize=200)(lambda text: tuple(ask(text, llm)))

    def goals(self, text: str) -> list[Hit]:
        first = find_goals(text, meaning=self.meaning)
        # with the meaning model the large one adds nothing any more, see docs/eval.md, and nobody has to wait for it
        if not first or first[0].sure or (self.meaning and self.meaning.values(text)):
            return first
        small = {h.id.split("--")[0]: h.id for h in first}
        order = together(list(small), list(self.ask(text)))[:4]
        return [Hit(id=small.get(goal) or micro_goal(text, goal), sure=False) for goal in order]
