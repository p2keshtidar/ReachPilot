"""Changes length or tone of a finished text. The model may only rephrase: whatever it adds is refused in code."""

import re

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.social import bad_sentences, clumsy_sentences
from reachpilot.writer import split_letter

STYLES = {
    "shorter": "Shorten the text to about half of its length. Keep what is asked for and the most important fact.",
    "friendlier": "Make the text warmer and more personal, as if to a neighbour you like. Not pushy, about the same length.",
    "formal": "Make the text more formal and businesslike, as in a letter to an authority. About the same length.",
}
SYSTEM = """You rewrite a German text. {style}
- Say only what the text already says. Add no facts, numbers, names, praise, promises or questions.
- Address the reader as "{address}", as the text does. Keep the person who speaks.
- Copy passages in quotation marks exactly or leave them out.
- No greeting and no sign-off: both are added later."""
REFUSED = "Die KI hat beim Umschreiben etwas hinzuerfunden. Dein Text bleibt deshalb, wie er ist."


class Rewritten(BaseModel):
    text: str = Field(description="The rewritten German text.")


def added(new: str, old: str, address: str) -> list[str]:
    """What the new text says and the old one did not: numbers, links, weekdays, praise, quotes, names."""
    out = bad_sentences(new, old) + clumsy_sentences(new, address)
    out += [q for q in re.findall(r"„([^“]+)“", new) if fold(q.strip(" .")) not in fold(old)]
    out += [m for m in re.findall(r"\b(?:Frau|Herrn?|Firma|Dr\.) [A-ZÄÖÜ][\wäöüß-]+", new) if m not in old]
    return list(dict.fromkeys(out))


def rewrite(text: str, style: str, address: str, llm: LLMProvider) -> str:
    greeting, core, goodbye = split_letter(text)
    if len(core.split()) < 6:
        raise LLMError("Der Text ist schon sehr kurz.")
    system = SYSTEM.format(style=STYLES[style], address=address)
    wrong: list[str] = []
    for _ in range(2):
        note = "\n\nLeave this out, the text does not say it:\n- " + "\n- ".join(wrong) if wrong else ""
        new = split_letter(llm.complete(system, f"Text:\n{core}{note}", Rewritten).text)[1]
        wrong = added(new, core, address)
        if style == "shorter" and len(new) > 0.85 * len(core):
            wrong.append("(it is still too long)")
        if not wrong and len(new.split()) >= 4:
            return "\n\n".join(x for x in (greeting, new, goodbye) if x)
    raise LLMError(REFUSED)
