"""What every search asks for itself: a table asks for the kitchen, the time and the number of people, a lawyer for the field of law and the language.

The questions stand in fields.txt. An answer is never decoration: it says which kind of place is looked for, what a match has to show, what would be
nice or what must not be. What somebody has typed already is chosen in the form, and what no question knows stays in the text fields."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from reachpilot.agent.fit import ANYBODY
from reachpilot.concepts import _slug, get, usual_places
from reachpilot.embed import fold
from reachpilot.food import KITCHENS, called, kitchen_of
from reachpilot.named import BRANDS, asked, kinds_in, split_compound
from reachpilot.profile import DEFAULT_RADIUS, TargetProfile, from_goal
from reachpilot.times import is_time, times_in
from reachpilot.told import _EMPTY_END, stem, ways

HOWS = ("kind", "any", "all", "one", "nice", "not", "about", "time", "seats", "note")
MANY = 8  # from so many people on the size of a place counts; smaller groups fit in nearly everywhere and nobody writes about them
OPEN_DAYS = ("montags", "dienstags", "mittwochs", "donnerstags", "freitags", "samstags", "sonntags", "am Wochenende")
OPEN_HOURS = ("morgens", "mittags", "abends", "nachts", *(f"um {h} Uhr" for h in range(6, 24)), "rund um die Uhr")


@dataclass(frozen=True)
class Choice:
    label: str  # on the button
    word: str  # what is looked for
    kinds: tuple[str, ...] = ()  # who else has it: Minibagger at a hire firm for building machines


@dataclass(frozen=True)
class Question:
    text: str
    how: str
    choices: tuple[Choice, ...] = ()
    said: str = ""  # what the message says before the answer: "Budget" before "8.000 €"

    @property
    def key(self) -> str:
        return f"q-{_slug(self.text)}"

    def line(self, answer: str) -> str:
        """How an answer in the user's own words stands in the message."""
        return f"{self.said}: {answer}" if self.said else f"{self.text} {answer}"

    def answer_in(self, lines: list[str]) -> str:
        """The line with the answer, also from before the names existed: 'Was darf es kosten? 8.000 €'."""
        return next((x for x in lines if x.startswith((self.line(""), f"{self.text} "))), "")


@dataclass
class Block:
    questions: list[Question] = field(default_factory=list)
    dropped: set[str] = field(default_factory=set)  # questions of the goal that make no sense for this sub-goal


def _choices(text: str, lists: dict[str, tuple[Choice, ...]]) -> tuple[Choice, ...]:
    out: list[Choice] = []
    for part in (x.strip() for x in text.split(";")):
        if part.startswith("@"):
            out += lists[part[1:]]
        elif part:
            said, _, kinds = part.partition(" > ")
            label, _, word = (x.strip() for x in said.partition(" = "))
            out.append(Choice(label, word or label, tuple(k.strip() for k in kinds.split(",") if k.strip())))
    return tuple(dict.fromkeys(out))


_KITCHEN = {k.word: called(k, "Restaurant") for k in KITCHENS}


def read(text: str) -> dict[str, Block]:
    lists: dict[str, tuple[Choice, ...]] = {}
    blocks: dict[str, Block] = {}
    block = Block()
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        try:
            if not line or line[0] == "#":
                continue
            if line[0] == "@":
                name, _, body = line[1:].partition(":")
                lists[name.strip()] = _choices(body, lists)
            elif line[0] == "[":
                block = blocks.setdefault(line.strip("[]"), Block())
            elif line[0] == "-":
                block.dropped.add(line[1:].strip())
            else:
                question, how, *rest = (x.strip() for x in line.split(" | "))
                said = rest.pop() if (how == "note" and rest) or (how == "about" and len(rest) > 1) else ""
                choices = _choices(rest[0], lists) if rest else ()
                if how == "kind":
                    choices = tuple(Choice(c.label, _KITCHEN.get(c.word, c.word)) for c in choices)
                block.questions.append(Question(question, HOWS[HOWS.index(how)], choices, said))
        except (KeyError, ValueError) as e:
            raise ValueError(f"fields.txt, Zeile {number}: {line[:80]!r} ({e})") from e
    return blocks


BLOCKS = read((Path(__file__).parent / "fields.txt").read_text(encoding="utf-8"))


@lru_cache(maxsize=1000)
def questions_of(concept: str, mode: str = "") -> tuple[Question, ...]:
    """The questions of a goal. A sub-goal asks its own ones first and then those of its goal, but not for the kind of place if that is clear."""
    plan = get(concept, mode)
    if plan.mode == "audience":
        return ()
    if not plan.base:  # a search from before the goals existed
        return tuple(Question(q, "note") for q in plan.questions)
    name = plan.id.split("-", 1)[1]  # without the door
    own = BLOCKS.get(name, Block())
    out = list(own.questions)
    if plan.micro[0]:
        known = {q.text for q in out} | own.dropped
        knows_kind = len(plan.industries) == 1 or any(q.how == "kind" for q in out)
        said = {c.word for q in out for c in q.choices}
        for q in BLOCKS.get(name.split("--")[0], Block()).questions:
            if q.text in known or (q.how == "kind" and knows_kind):
                continue
            left = tuple(c for c in q.choices if c.word not in said)
            if left or not q.choices:
                out.append(replace(q, choices=left))
    return tuple(sorted(out, key=lambda q: q.how == "note"))


@lru_cache(maxsize=1)
def _english() -> dict[str, str]:
    out = {}
    for line in (Path(__file__).parent / "fields_en.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("same: "):
            out |= {word.strip(): word.strip() for word in line[6:].split(";")}
        elif line.strip() and line[0] != "#":
            out |= dict(pair.strip().split(" = ", 1) for pair in line.split(";") if " = " in pair)
    return out


def in_english(text: str) -> str:
    """The question or the word on a button. What is looked for stays German: that is how the websites say it."""
    return _english().get(text, text)


@lru_cache(maxsize=1)
def _labels() -> dict[str, str]:
    """What is looked for -> the word on the button."""
    return {c.word: c.label for b in BLOCKS.values() for q in b.questions for c in q.choices}


def shown(demand: str, english: bool = False) -> str:
    """'Türkisch oder Arabisch oder Persisch' -> 'Türkisch, Arabisch oder Persisch', or 'Turkish, Arabic or Persian'. Anything else stays as it is."""
    without = demand.startswith("Ohne ")
    parts = demand.removeprefix("Ohne ").split(" oder ")
    if any(p not in _labels() for p in parts) or (len(parts) < 2 and not english):
        return demand
    words = [in_english(_labels()[p]) for p in parts] if english else parts
    said = f"{', '.join(words[:-1])} {'or' if english else 'oder'} {words[-1]}" if len(words) > 1 else words[0]
    return f"{'no' if english else 'Ohne'} {said}" if without else said


def defaults(concept: str, mode: str) -> list[str]:
    """Kinds of places that are looked for as long as nobody chooses others. In the open data a town is enough."""
    plan = get(concept, mode)
    return [] if set(plan.sources) - {"map"} else plan.industries or usual_places(concept)


@lru_cache(maxsize=20_000)
def same(a: str, b: str) -> bool:
    """'Hunde' and 'Hund', 'Außenplätze' and 'Terrasse', 'Geigenunterricht' and 'Geige': each of them answers the other one."""
    x, y = fold(a).strip(), fold(b).strip()
    if x == y or [stem(w) for w in x.split()] == [stem(w) for w in y.split()]:
        return True
    first, end = split_compound(x) if " " not in x else ("", "")
    if len(first) > 3 and end in _EMPTY_END and not split_compound(y)[0]:
        return same(first, y)
    return bool(_answers(a).fullmatch(y) and _answers(b).fullmatch(x))


@lru_cache(maxsize=5000)
def _answers(wish: str) -> re.Pattern:
    return re.compile(rf"(?:{ways(wish).pattern})\w{{0,3}}")


@dataclass
class State:
    """The form as it stands: what is chosen, and what is left for the text fields."""

    chosen: dict[str, list[str]] = field(default_factory=dict)  # key of a question -> words; of a time the day and the hour
    own: dict[str, str] = field(default_factory=dict)  # a choice -> how the request says it: Geige -> Geigenunterricht
    shown: str = ""  # what a match has to show because of the chosen kind of place, see _as_typed
    kinds: list[str] = field(default_factory=list)
    brought: list[str] = field(default_factory=list)  # kinds of places that are there because of an answer: Tennis -> Tennisverein
    must: list[str] = field(default_factory=list)
    nice: list[str] = field(default_factory=list)
    no: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)

    def take(self, question: Question, said: list[str]) -> list[str]:
        """The choices somebody has made with their own words. They are taken out of the list."""
        out, names = [], {fold(c.word) for c in question.choices}
        for choice in question.choices:
            exact = next((s for s in said if fold(s) in (fold(choice.word), fold(choice.label))), None)
            found = exact or next((s for s in said if fold(s) not in names and same(s, choice.word)), None)
            if found is not None:
                said.remove(found)
                self.own[choice.word] = found
                out.append(choice.word)
        return out

    def take_any(self, question: Question, said: list[str]) -> list[str]:
        """'Türkisch oder Arabisch' is one demand and two choices."""
        for demand in said:
            parts = demand.split(" oder ")
            words = [next((c.word for c in question.choices if fold(p) == fold(c.word) or same(p, c.word)), "") for p in parts]
            if len(parts) > 1 and all(words):
                said.remove(demand)
                self.own |= dict(zip(words, parts, strict=True))
                return words
        return self.take(question, said)


_SEATS = re.compile(r"Platz für (\d+) Personen")
_WHEN = re.compile(r"(?:((?:\w+tags)(?: und \w+tags)*|am Wochenende)\b)? ?(.*?) ?geöffnet")
_MATTERS = ("Wichtig ist mir: ", "Wichtig ist uns: ")
_WE_ARE = re.compile(r"Wir sind (\d+) Personen")
_OF_WORK = re.compile(r"nacht|schicht|wochenend|bereitschaft|reisetaetig|ueberstund|akkord")
PROVIDES = {"offers", "advisor", "appointment", "venue", "housing", "suppliers", "places"}  # the match has what the user asks for


def _as_typed(chosen: list[str], concept: str, mode: str) -> tuple[list[str], str]:
    """'Kegelbahn' for a birthday means what it means when somebody types it: a bowling lane, or a restaurant that shows one. Returns the kinds to
    look for and what they have to show."""
    if get(concept, mode).base not in PROVIDES or mode != "inquiry":
        return chosen, ""
    usual = defaults(concept, mode)
    found = [asked(k, usual) if not kitchen_of(k) else None for k in chosen]
    if not found or any(a is None or k not in a.kinds or not a.details for k, a in zip(chosen, found, strict=True)):
        return chosen, ""
    shown = [a.details[0] if len(a.details) == 1 else k for k, a in zip(chosen, found, strict=True)]
    return list(dict.fromkeys(k for a in found for k in a.kinds)), " oder ".join(shown)


def _kinds_of(profile: TargetProfile, questions: tuple[Question, ...], out: State) -> None:
    """Which kinds of places are chosen. 'Kegelbahn' alone, if the restaurants are only there because they may have one."""
    asking, usual = [q for q in questions if q.how == "kind"], {fold(d) for d in defaults(profile.concept, profile.mode)}
    offered = [c.word for q in asking for c in q.choices]
    for demand in out.must:
        parts = [fold(p) for p in demand.split(" oder ")]
        named = [next((w for w in offered if fold(w) == p or w in [k for k, _, _ in kinds_in(p)]), "") for p in parts]
        if all(named) and {*_as_typed(named, profile.concept, profile.mode)[0]} == {*profile.industries}:
            out.must.remove(demand)
            out.chosen |= {q.key: [c.word for c in q.choices if c.word in named] for q in asking}
            out.kinds, out.shown = [], demand
            return
    if get(profile.concept, profile.mode).own_matter and usual <= {fold(k) for k in out.kinds}:
        by_answers = {k for q in questions for c in q.choices if c.word in out.chosen.get(q.key, []) for k in c.kinds}
        out.brought = [k for k in out.kinds if k in by_answers and fold(k) not in usual]
        out.kinds = [k for k in out.kinds if k not in out.brought]
    if asking and all(fold(k) in usual for k in out.kinds) and (len(out.kinds) == len(usual) or not any(k in offered for k in out.kinds)):
        out.kinds = []  # "Restaurant" counts as long as nobody chooses a kitchen, and nobody has to take it away first
    out.chosen |= {q.key: out.take(q, out.kinds) for q in asking}


def _also_typed(question: Question, profile: TargetProfile) -> list[str]:
    """'Eigentumswohnung in Offenbach': the goal knows the word already, but such a flat is worth more than any other."""
    if profile.mode != "inquiry" or get(profile.concept, profile.mode).who != "person":
        return []
    return [c.word for c in question.choices if any(same(w, c.word) for w in re.findall(r"[\w-]{4,}", profile.offer_summary))]


def state_of(profile: TargetProfile) -> State:
    """What of a request is an answer to one of the questions, and what is not."""
    wished = {fold(n) for n in profile.own_wishes()}
    out = State(
        kinds=list(profile.industries),
        must=list(profile.must_have),
        nice=list(profile.nice_to_have),
        no=list(profile.exclusions),
        details=[x for x in profile.details.splitlines() if x.strip() and not x.startswith(_MATTERS)],
    )
    questions = questions_of(profile.concept, profile.mode)
    for q in questions:
        found: list[str] = []
        if q.how in ("all", "one"):
            found = out.take(q, out.must)
        elif q.how == "any":
            found = out.take_any(q, out.must)
        elif q.how == "nice":
            wishes = [n for n in out.nice if fold(n) in wished]
            found = [*out.take(q, wishes), *out.take(q, out.must), *_also_typed(q, profile)]
            found = [c.word for c in q.choices if c.word in found]
            out.nice = [n for n in out.nice if fold(n) not in wished or n in wishes]
        elif q.how == "not":
            unwanted = [x.removeprefix("Ohne ") for x in out.must if x.startswith("Ohne ")]
            found = list(dict.fromkeys([*out.take(q, unwanted), *out.take(q, list(out.no))]))
            out.must = [x for x in out.must if x.removeprefix("Ohne ") not in found]
            out.no = [x for x in out.no if not any(same(x, f) for f in found)]
        elif q.how == "time" and (when := next((m for m in out.must if is_time(m)), "")):
            out.must.remove(when)
            m = _WHEN.fullmatch(when)
            found = [m[1] or "", m[2] or ""] if m else ["", ""]
        elif q.how == "seats":
            for lines, form in ((out.details, _WE_ARE), (out.must, _SEATS)):
                if line := next((x for x in lines if form.fullmatch(x)), ""):
                    lines.remove(line)
                    found = [form.fullmatch(line)[1]]
        elif q.how in ("note", "about") and (line := q.answer_in(out.details)):
            out.details.remove(line)
            answer = line.removeprefix(f"{q.text} ").removeprefix(q.line(""))
            found = [answer] if q.how == "note" else [c.word for c in q.choices if c.label in answer.split(", ")]
        out.chosen[q.key] = found
    _kinds_of(profile, questions, out)
    out.must = [m for m in out.must if m not in _brought(profile.concept, profile.mode)]
    return out


def _brought(concept: str, mode: str) -> list[str]:
    """What the goal itself demands and no question asks for: whoever chose 'Familienrecht' as their goal needs no line that says it again."""
    offered = {c.word for q in questions_of(concept, mode) for c in q.choices}
    return [m for m in get(concept, mode).must if m not in offered]


def _narrower(kinds: list[str]) -> list[str]:
    """'Restaurant' makes way for 'Persisches Restaurant': both together would find every restaurant."""
    places = {fold(k).split()[-1].split("-")[-1] for k in kinds if kitchen_of(k)}
    return [k for k in kinds if fold(k) not in places]


def _both(first: list[str], second: list[str]) -> list[str]:
    known = {fold(x) for x in first}
    return [*dict.fromkeys(first), *(x for x in dict.fromkeys(second) if fold(x) not in known)]


@dataclass
class _Answers:
    """Goes through the questions and collects what the answers mean."""

    profile: TargetProfile
    given: Mapping[str, list[str]]
    before: TargetProfile
    kinds: list[str] = field(default_factory=list)
    must: list[str] = field(default_factory=list)
    nice: list[str] = field(default_factory=list)
    no: list[str] = field(default_factory=list)
    also: list[str] = field(default_factory=list)  # kinds of places the answers bring along
    lines: list[str] = field(default_factory=list)  # for the message
    spoken: list[str] = field(default_factory=list)  # what the message has to say because the request does not

    def __post_init__(self) -> None:
        self.old = state_of(self.before)
        self.request = fold(self.profile.offer_summary)
        self.brought = get(self.profile.concept, self.profile.mode).must

    def says(self, choice: Choice) -> bool:
        """Whether the request itself or the goal says it already."""
        return choice.word in self.brought or any(ways(w).search(self.request) for w in (choice.word, choice.label))

    def one(self, key: str) -> str:
        return next((x.strip() for x in self.given.get(key, []) if x.strip()), "")

    def read(self, q: Question) -> None:
        chosen = [c for c in q.choices if c.word in self.given.get(q.key, [])]
        chosen = chosen[:1] if q.how == "one" else chosen
        words = [self.old.own.get(c.word, c.word) for c in chosen]  # the user's own words stay as they are
        # elsewhere a typed word has found its places already
        known = [] if get(self.profile.concept, self.profile.mode).own_matter else self.old.chosen.get(q.key, [])
        self.also += [k for c in chosen if c.word not in known for k in c.kinds]
        if q.how == "kind":
            self.kinds += [c.word for c in chosen]
        elif q.how == "nice":  # "mit Balkon" stays a demand, although the form asks for it as a wish
            self.must += [w for w in words if w in self.before.must_have]
            self.nice += [w for w in words if w not in self.before.must_have]
        elif q.how == "not":
            self.no += words
            self.must += [f"Ohne {w}" for w in words if _OF_WORK.search(fold(w))]
        elif q.how in ("all", "one"):
            self.must += words
            self.spoken += [c.label for c in chosen if not self.says(c)]
        elif q.how == "any" and words:
            self.must.append(" oder ".join(words))
            *more, last = [c.label for c in chosen]
            self.spoken += [f"{', '.join(more)} oder {last}" if more else last] if not any(map(self.says, chosen)) else []
        elif q.how == "time":
            when = " ".join(x for x in (self.one(f"{q.key}-day"), self.one(f"{q.key}-hour")) if x)
            if when and is_time(f"{when} geöffnet"):
                self.must.append(f"{when} geöffnet")
                self.spoken += [f"am liebsten {when}"] if times_in(self.profile.offer_summary) != self.must[-1] else []
        elif q.how == "seats" and re.fullmatch(r"[1-9]\d{0,4}", many := self.one(q.key)):
            self.must += [f"Platz für {many} Personen"] if int(many) >= MANY else []
            self.lines += [f"Wir sind {many} Personen"] if many != "1" and not re.search(rf"\b{many}\b", self.request) else []
        elif q.how == "about" and chosen:
            self.lines.append(q.line(", ".join(c.label for c in chosen)))
        elif q.how == "note" and (answer := " ".join(self.one(q.key).split())):
            self.lines.append(q.line(answer))

    def places(self, questions: tuple[Question, ...]) -> list[str]:
        """The kinds of places to look for. Who changes nothing gets what was looked for before."""
        asking, typed = [q for q in questions if q.how == "kind"], self.profile.industries
        usual = defaults(self.profile.concept, self.profile.mode)
        same_kinds = {*self.kinds} == {w for q in asking for w in self.old.chosen[q.key]}
        if {*typed} == {*self.old.kinds} and same_kinds:
            self.must += [self.old.shown] if self.old.shown else []
            anybody = self.also and {*self.before.industries} <= ANYBODY  # "türkisch" is no wish for a locksmith
            return _both([] if anybody else [k for k in self.before.industries if k not in self.old.brought], self.also)
        if not asking:
            return typed
        if self.kinds and not typed:
            kinds, shown = _as_typed(self.kinds, self.profile.concept, self.profile.mode)
            self.must += [shown] if shown else []
            return _narrower(kinds)
        return _narrower(_both(self.kinds, typed)) or _both(usual, self.also)


def answered(profile: TargetProfile, given: Mapping[str, list[str]], before: TargetProfile) -> TargetProfile:
    """The profile with the answers of the form. profile: its lists hold only what stands in the text fields. before: as the form was opened.
    Who changes nothing searches for exactly what they have typed."""
    found, questions = _Answers(profile, given, before), questions_of(profile.concept, profile.mode)
    for q in questions:
        found.read(q)
    kinds, must = _with_others(found.places(questions), [*found.must, *_brought(profile.concept, profile.mode)])
    if profile.mode == "inquiry" and found.spoken:
        we = get(profile.concept, profile.mode).who in ("company", "group") or bool(re.search(r"\b(?:wir|uns)\b", found.request))
        found.lines.append(f"{_MATTERS[we]}{', '.join(found.spoken)}")
    return profile.model_copy(
        update={
            "industries": kinds,
            "must_have": _both(must, profile.must_have),
            "nice_to_have": _both(found.nice, profile.nice_to_have),
            "picked": found.nice,
            "exclusions": _both(found.no, profile.exclusions),
            "details": "\n".join([*found.lines, *([profile.details] if profile.details else [])]),
        }
    )


def notes_of(profile: TargetProfile) -> tuple[list[str], list[str]]:
    """What the message says besides the request: the answers from the form, and what somebody has written freely."""
    named = tuple(q.line("") for q in questions_of(profile.concept, profile.mode) if q.said) + _MATTERS
    lines = [x.strip() for x in profile.details.splitlines() if x.strip()]
    answers = [x for x in lines if x.startswith(named) or _WE_ARE.fullmatch(x)]
    return answers, [x for x in lines if x not in answers]


def _with_others(kinds: list[str], must: list[str]) -> tuple[list[str], list[str]]:
    """Who else has it: a Persian restaurant that caters is as good as a Persian caterer, and the garage of a brand belongs to its dealer."""
    chosen = [w for m in must for w in m.split(" oder ")]
    if "Catering" in kinds:
        kitchens = [_KITCHEN[w] for w in chosen if w in _KITCHEN]
        return [*(k for k in kinds if not kitchen_of(k)), *kitchens], [*must, "Catering"] if kitchens else must
    if "Werkstatt" in kinds and any(fold(w) in BRANDS for w in chosen):
        return list(dict.fromkeys([*kinds, "Autohaus"])), must
    return kinds, must


def moved(profile: TargetProfile, to: str, fresh: TargetProfile | None) -> TargetProfile:
    """The same request with another sub-goal: 'Bar' instead of 'Restaurant'. fresh: the request read with the eyes of the new goal.
    What has been chosen or typed comes along, what the old goal brought by itself does not."""
    old, new = get(profile.concept, profile.mode), get(to, profile.mode)
    brought = {fold(x) for x in [*old.must, *old.nice, *old.no]}
    fresh = fresh or TargetProfile(
        mode=profile.mode,
        offer_summary=profile.offer_summary,
        industries=defaults(to, profile.mode),
        must_have=new.must,
        nice_to_have=new.nice,
        exclusions=new.no,
        radius_km=new.radius or DEFAULT_RADIUS.get(profile.mode, 25),
        **from_goal(new),
    )
    usual = defaults(to, profile.mode)
    possible = {c.word for q in questions_of(to, profile.mode) if q.how == "kind" for c in q.choices} | {*usual}
    not_mine = {*defaults(profile.concept, profile.mode), *state_of(profile).brought}
    kept = [k for k in profile.industries if k in possible and k not in not_mine]
    said = [k for k in fresh.industries if k in possible]  # "Restaurant mit Terrasse" says nothing about the bar somebody wants now

    def with_own(name: str) -> list[str]:
        mine = [x for x in getattr(profile, name) if fold(x) not in brought]
        return list(dict.fromkeys([*mine, *(x for x in getattr(fresh, name) if not any(same(x, m) for m in mine))]))

    return profile.model_copy(
        update={
            "concept": to,
            "industries": kept or said or usual or fresh.industries,
            "employment_type": new.employment or profile.employment_type,
            "must_have": with_own("must_have"),
            "nice_to_have": with_own("nice_to_have"),
            "exclusions": with_own("exclusions"),
            "keywords": profile.keywords or fresh.keywords,
            "details": profile.details or fresh.details,
        }
        | from_goal(new)
    )
