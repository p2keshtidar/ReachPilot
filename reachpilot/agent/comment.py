"""A comment on somebody's post, from the text the user copied. The model writes, code throws out advertising, praise and inventions."""

import re

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.social import bad_sentences

SYSTEM = """You help somebody take part in a professional conversation. Write a short German comment on the post below.
- Pick ONE concrete point from the post and say what it makes you think of.
- End with one honest question about exactly that point.
- 2 or 3 short sentences, address the author as "Sie".
- Never advertise, never mention an offer, a company, a link or yourself as an expert. No praise such as "toller Beitrag", no hashtags,
  no emojis. Do not claim any experience, number or fact that is not in the post."""
_ADVERT = re.compile(
    r"\b(wir bieten|wir helfen|wir unterstuetz|unser(?:e[mnrs]?)? (?:angebot|loesung|leistung|produkt|team|kunden)|bei uns|gern helfe|melden sie sich"
    r"|schreiben sie mir|kontaktieren|kennenlerngespraech|rabatt|kostenlos|www\.|https?:)"
)
_PRAISE = re.compile(r"\b(toller?|tolle[nrs]?|super|grossartig\w*|klasse|spannender beitrag|danke fuer den beitrag|gut geschrieben|wertvoll\w*)\b")
MOST = 420


class Comment(BaseModel):
    text: str = Field(description="The German comment, 2 or 3 sentences, ending with a question.")


def _words(text: str) -> set[str]:
    return {w[:7] for w in re.findall(r"[a-z0-9]{5,}", fold(text))}


def wrong_with(text: str, post: str) -> list[str]:
    low = fold(text)
    out = [m.group(0) for m in _ADVERT.finditer(low)] + [m.group(0) for m in _PRAISE.finditer(low)] + bad_sentences(text, post)
    if not text.rstrip().endswith("?"):
        out.append("(it has to end with a question)")
    if len(text) > MOST or len(text.split()) < 8:
        out.append("(2 or 3 short sentences)")
    if len(_words(text) & _words(post)) < 2:
        out.append("(it does not talk about the post)")
    return list(dict.fromkeys(out))


def _sentences(post: str) -> list[str]:
    parts = (s.strip(" -•") for s in re.split(r"(?<=[.!?])\s+|\n+", post))
    return [s.rstrip(" .!") for s in parts if 5 <= len(s.split()) <= 18 and not s.endswith("?") and not re.search(r"[#@]|http", s)]


def suggestions(post: str) -> list[str]:
    """At once and without the model: each picks up something from the post, claims nothing and ends with a question."""
    if len(post.split()) < 8:
        raise LLMError("Füge den ganzen Beitrag ein, dann findet sich ein Punkt zum Anknüpfen.")
    out, parts = [], _sentences(post)
    if parts:
        best = max(parts, key=lambda s: (bool(re.search(r"\d", s)), len(s)))
        out.append(f"„{best}“: An diesem Punkt bin ich hängen geblieben. Was war dabei die größte Hürde?")
    number = re.search(r"\b(\d[\d.,]*\s+(?:[a-zäöüß]+\s+)?[A-ZÄÖÜ][a-zäöüß]+)", post)
    if number:
        out.append(f"{number[1]}: Hätten Sie das am Anfang gedacht, und was würden Sie heute anders machen?")
    out.append("Wie sind Sie dabei vorgegangen, und was ist Ihr nächster Schritt bei dem Thema?")
    return out


def comment_on(post: str, llm: LLMProvider) -> str:
    """The version of the language model, or nothing if it advertises, flatters or misses the point twice."""
    wrong: list[str] = []
    for _ in range(2):
        notes = "\n\nWrite it differently, this must not be in it:\n- " + "\n- ".join(wrong) if wrong else ""
        try:
            text = " ".join(llm.complete(SYSTEM, f"Post:\n{post[:3000]}{notes}", Comment).text.split()).strip(' "„“')
        except LLMError:
            return ""
        wrong = wrong_with(text, post)
        if not wrong:
            return text
    return ""
