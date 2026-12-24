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
REFUSED = "Das ist der KI nicht gelungen, ohne etwas hinzuzuerfinden. Dein Text bleibt deshalb, wie er ist."


class Rewritten(BaseModel):
    text: str = Field(description="The rewritten German text.")


_PRAISE = re.compile(  # words a model likes to add to make a text "warmer" or "more professional"
    r"\b(umfassend|hochwertig|frisch|gemütlich|liebevoll|köstlich|lecker|professionell|zuverlässig|einmalig|besonder|erstklassig|kompetent|"
    r"langjährig|erfahren|exzellent|optimal|ideal|traumhaft|wunderbar|toll|großartig)\w*",
    re.I,
)
_I, _WE = re.compile(r"\b(ich|mir|mich|mein\w*)\b", re.I), re.compile(r"\b(wir|uns|unser\w*)\b", re.I)


def added(new: str, old: str, address: str) -> list[str]:
    """What the new text says and the old one did not: numbers, links, weekdays, praise, quotes, names, another speaker."""
    out = bad_sentences(new, old) + clumsy_sentences(new, address)
    out += [q for q in re.findall(r"„([^“]+)“", new) if fold(q.strip(" .")) not in fold(old)]
    out += [m for m in re.findall(r"\b(?:Frau|Herrn?|Firma|Dr\.) [A-ZÄÖÜ][\wäöüß-]+", new) if m not in old]
    out += [m.group(0) for m in _PRAISE.finditer(new) if fold(m.group(0))[:6] not in fold(old)]
    for speaker, other in ((_I, _WE), (_WE, _I)):  # "wir backen" must not become "ich backe"
        if speaker.search(new) and not speaker.search(old) and other.search(old):
            out.append(speaker.search(new).group(0))
    return list(dict.fromkeys(out))


def _keep_question(new: str, old: str) -> str:
    """What a letter asks for must not get lost when it becomes shorter."""
    asked = [x.strip() for x in re.split(r"(?<=[.!?])\s+", old) if x.strip().endswith("?")]
    still_there = "?" in new or re.search(r"\bob (Sie|du|ihr)\b", new)
    return new if still_there or not asked else f"{new} {asked[-1]}"


def rewrite(text: str, style: str, address: str, llm: LLMProvider) -> str:
    greeting, core, goodbye = split_letter(text)
    if len(core.split()) < 6:
        raise LLMError("Der Text ist schon sehr kurz.")
    system = SYSTEM.format(style=STYLES[style], address=address)
    wrong: list[str] = []
    for _ in range(3):
        note = "\n\nWrite it differently and leave this out, the text does not say it:\n- " + "\n- ".join(wrong) if wrong else ""
        new = _keep_question(split_letter(llm.complete(system, f"Text:\n{core}{note}", Rewritten).text)[1], core)
        wrong = added(new, core, address)
        if style == "shorter" and len(new) > 0.85 * len(core):
            wrong.append("(it is still too long)")
        if fold(new) == fold(core):
            wrong.append("(nothing has changed yet)")
        if not wrong and len(new.split()) >= 4:
            if greeting.endswith(","):  # follows a comma
                new = re.sub(r"^(Ich|Wir|Mein|Meine|Unser|Unsere)\b", lambda m: m.group(1).lower(), new)
            return "\n\n".join(x for x in (greeting, new, goodbye) if x)
    raise LLMError(REFUSED)
