"""Finds the goal somebody means in everyday words: "Unser Wasserhahn tropft" leads to "Handwerker finden: Klempner".

A small model trained on phrases.txt does this better and a thousand times faster than the local 8B model did, see docs/eval.md."""

import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from reachpilot.concepts import TREE, Concept
from reachpilot.embed import fold
from reachpilot.meaning import Meaning
from reachpilot.textmodel import TextModel, read_examples

GOALS = {c.id: c for c in TREE if not c.micro[0]}
MICRO: dict[str, list[Concept]] = {g: [c for c in TREE if c.id.startswith(f"{g}--")] for g in GOALS}
UNSURE = -0.7  # below this the model has seen nothing like it
SURE = 0.25  # this far ahead of the second, the first answer is right nine times out of ten
CLOSE = 0.35  # goals this far behind a sure one are not worth showing
BOTH_UNSURE, BOTH_SURE = -1.42, 0.4  # the same with the meaning added, see meaning.py: three out of four are sure, 96 % of those right


class Hit(BaseModel):
    id: str
    sure: bool  # clearly ahead of all others


def examples(words: bool = True) -> list[tuple[str, str]]:
    """Sentences and the goals they mean. words: with the search words of the catalogue, one by one."""
    found = read_examples(Path(__file__).parent / "phrases.txt")
    for goal, c in GOALS.items():
        if not words:
            found += [(text, goal) for text in (c.example, c.goal[0], *(f"{c.goal[0]} {m.micro[0]}" for m in MICRO[goal])) if text]
            continue
        own = [c.example, *c.goal, *c.words]
        for m in MICRO[goal]:  # "Kaufen" alone would pull everything towards flats, so a title always comes with its goal
            own += [f"{c.goal[i]} {m.micro[i]}" for i in (0, 1)] + [w for w in m.words if w not in c.words]
        found += [(text, goal) for text in own if text]
    return found


@lru_cache(maxsize=1)
def model() -> TextModel:
    return TextModel(examples(), clean, strictness=0.1)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def _same(a: str, b: str) -> bool:
    """'zaehne' and 'zahn' are not, but 'steckdosen' and 'steckdose' are the same word."""
    short, long = sorted((a, b), key=len)
    return a == b or (len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3)


def micro_goal(text: str, goal: str) -> str:
    """The micro goal whose words appear in the text, or the goal itself if none or several fit equally well."""
    if goal not in GOALS:  # precise already
        return goal
    general = {w for phrase in [*GOALS[goal].goal, *GOALS[goal].words] for w in _words(phrase)} | FILLER | ONE | MANY
    # "Unser Kindergarten sucht" looks for no kindergarten, but "mein Fahrrad" is what it is about
    others = re.sub(r"\b[Uu]nsere?\s+(?:Kindergarten|Kita|Schule|Praxis|Kanzlei|Verein|Klub|Club|Firma|Restaurant|Café|Hotel)\b", " ", text)
    typed = [w for w in _words(others) if len(w) > 2]
    points = []
    for m in MICRO[goal]:
        own = {w for w in _words(m.micro[0]) if len(w) > 3 and w not in FILLER | ONE | MANY}  # "Fahrrad" decides, though it stands in the goal too
        known = own | {w for phrase in [*m.micro, *m.must, *m.words] for w in _words(phrase) if len(w) > 2 and w not in general}
        # "Kitaplatz" is about the Kita
        points.append((sum(any(_same(t, k) or (k in own and t.startswith(k)) for k in known) for t in typed), m.id))
    points.sort(reverse=True)
    if not points or points[0][0] == 0 or (len(points) > 1 and points[1][0] == points[0][0]):
        return goal
    return points[0][1]


# Words that stand in every request and say nothing about its goal. Who is speaking does say something, so "ich" and "wir" become marks.
FILLER = set(
    """hallo hi hey test new make have can
    ich wir mir mich uns man du sie er es ihr sich der die das den dem des ein eine einen einem einer eines und oder aber
    auch als am an auf aus bei bin ist sind war wird werden wurde fuer im in ins mit nach ueber um von vom vor zu zum zur so sehr noch schon nur
    mehr nicht kein keine keinen dass was wie wo wer welche welcher welches wann warum ob wenn weil bis durch ohne gegen unter zwischen
    suche suchen sucht gesucht such brauche brauchen braucht benoetige benoetigen benoetigt moechte moechten will wollen wuerde wuerden kann
    koennen koennte darf muss muessen soll sollen haben habe hat hatte hilfe helfen hilft moeglichkeit moeglichkeiten wege weg ideen idee tipps
    unterstuetzung jemand jemanden person personen leute menschen naehe umgebung region stadt gibt geben finde finden findet privatperson
    privatpersonen passende passenden passender geeignete geeigneten geeigneter gute guten guter gutes gut beste besten bester schoene schoenen
    schoenes neue neuen neuer neues gern gerne bitte dringend schnell sofort guenstig guenstige guenstigen berlin muenchen hamburg koeln
    frankfurt stuttgart leipzig dresden hannover bremen nuernberg mainz kassel bonn ulm kiel deutschland bayern
    the a an of to for in on and or i we is are need want looking find some someone with me us help""".split()
)
ONE = set("ich mir mich mein meine meinen meiner meinem meines my i".split())
MANY = set("wir uns unser unsere unseren unserer unserem unseres our we".split())


def clean(text: str) -> str:
    words = _words(text)
    left = [w for w in words if w not in FILLER and w not in ONE and w not in MANY]
    side = ["wirwir"] if MANY & set(words) else ["ichich"] if ONE & set(words) else []
    return " ".join(left + side) if left else " ".join(words)


_CRISIS = re.compile(
    r"selbstmord|suizid|umbringen|nicht mehr leben|sterben will|will sterben|mir das leben nehmen|"
    r"suicide|kill myself"
)
_VIOLENCE = re.compile(
    r"(schlaegt|verpruegelt|bedroht|misshandelt|wuergt|vergewaltigt?|stalkt) (mich|uns)|hausliche gewalt gegen mich|(hits|beats|abuses|rapes) me"
)
_PRIVATE = re.compile(
    r"\b(adresse|anschrift|wohnort|telefonnummer|handynummer) (von|vom|meine[rs]?|der|des) (ex\b|frau|herrn?|nachbar)|"
    r"\bwo wohnt\b|\b(ex|exfreund(in)?|exmann|exfrau|ex freund(in)?|ex mann|ex frau) (finden|ausfindig|suchen)"
)


NOTICES = {"crisis": _CRISIS, "violence": _VIOLENCE, "private": _PRIVATE}


def notice(text: str) -> str:
    """Some sentences need something else than a goal: a helpline, or a clear no. Returns crisis, violence, private or ''."""
    said = " ".join(_words(text))
    for name, pattern in NOTICES.items():
        if pattern.search(said):
            return name
    return ""


def find_goals(text: str, most: int = 4, meaning: Meaning | None = None) -> list[Hit]:
    """The best goals for a sentence. Empty if the sentence has nothing to do with any of them. meaning: the embedding model, if there is one."""
    if not set(_words(text)) - FILLER - ONE - MANY:
        return []
    ranked, unsure, ahead = model().rank(text), UNSURE, SURE
    if meant := meaning.values(text) if meaning else {}:  # a goal newer than its weights keeps a fair chance
        usual = sorted(meant.values())[len(meant) // 2]
        ranked = sorted(((goal, value + meant.get(goal, usual)) for goal, value in ranked), key=lambda x: -x[1])
        unsure, ahead = BOTH_UNSURE, BOTH_SURE
    ranked = ranked[: most + 1]
    best = ranked[0][1]
    if best < unsure:
        return []
    sure = best - ranked[1][1] > ahead
    # a clear answer stands alone; when in doubt, seeing four goals helps more than seeing the wrong one
    kept = [goal for goal, value in ranked[:most] if not sure or value >= best - CLOSE]
    return [Hit(id=micro_goal(text, goal), sure=i == 0 and sure) for i, goal in enumerate(kept)]


def for_browser() -> dict:
    """Everything demo_site/goals.js needs to do the same without a server."""
    ignore = [sorted(FILLER), sorted(ONE), sorted(MANY)]
    notices = {k: p.pattern for k, p in NOTICES.items()}
    unsure = UNSURE - 0.1  # the shrunken model gives every sentence a little less
    return model().small() | {"ignore": ignore, "unsure": unsure, "sure": SURE, "close": CLOSE, "notices": notices}
