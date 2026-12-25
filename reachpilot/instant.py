"""Fills the form from the description without a language model, so that it is there at once.

Only when place and kind are clear. Otherwise the language model reads the description as before, and in both cases it adds
suggestions to the form while the user is already looking at it."""

import re

from reachpilot.concepts import get, usual_places
from reachpilot.embed import fold
from reachpilot.food import diets_in, narrowed
from reachpilot.geo import Point, at_town, is_known_place
from reachpilot.profile import (
    DEFAULT_RADIUS,
    EMPLOYMENT,
    TargetProfile,
    _addressed,
    _only_repeats,
    _places,
    employment_in,
    from_goal,
    is_known_word,
    is_soft,
    named_fields,
    seats,
    subject_in,
    topics_in,
    trades_in,
)

_PLACE = re.compile(
    r"\b(?:in|aus|bei|um|Raum|nahe|nach|von)\s+((?:Bad |Sankt |St\. )?[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)*"
    r"(?: am Main| am Rhein| an der \w+| im Breisgau| \([^)]+\))?)"
)
_END = (
    r"(?=[.;!?]|,\s*(?:gern|am |bis|ab|der|die|das|denn|weil)|"
    r"\s+(?:für|in|im|bei|suche|gesucht|haben|hat|ist|sind|machen|bis|ab|vermieten|anbieten)\b|$)"
)
_WITH = re.compile(rf"\bmit\s+(?!meine|unsere|dem\b|der\b|einander)(.+?){_END}")
_MUST = re.compile(
    r"([A-ZÄÖÜ][\wäöüß+#-]*(?: [A-ZÄÖÜ][\w-]+)?)\s+(?:ist|sind|wäre)\s+(?:eine? )?"
    r"(?:Pflicht|Muss|nötig|notwendig|Voraussetzung|wichtig|Bedingung)"
)
_NOT = re.compile(r"\b(?:[Kk]ein(?:e|en|er)?|[Oo]hne)\s+((?:[a-zäöüß]+[ns]?\s+)?[A-ZÄÖÜ][\wäöüß-]+)")
_LAW = re.compile(r"\b(?:für|im|in)\s+([A-ZÄÖÜ][a-zäöüß]*recht)\b")
_ARTICLE = re.compile(
    r"^(?:mit |auch )*(?:ein(?:e[mnrs]?)?|der|die|das|dem|den|etwas|viel|gute[nmrs]?|große[rnms]?|eigene[nmrs]?)\s+|^(?:mit|auch)\s+", re.I
)
_OF_SIZE = re.compile(r"^\d+\s|^(?:etwa|ca\.?|rund|bis zu)\s+\d+|\b(?:Gäste|Personen|Leute|Quadratmeter|Jahre|Euro|Mitglieder|Kinder)n?\b")


def places_in(text: str) -> list[str]:
    """Words that stand where a town would stand. Whether they are towns is asked on the map."""
    found = [m[1].strip() for m in _PLACE.finditer(text)]
    return [x for x in dict.fromkeys(found) if not is_known_word(x) and not re.search(r"(?:zeit|recht|bereich|firma|verein|jahr|monat)$", x, re.I)]


_SMALL_PLACE = re.compile(r"\b(?:in|aus|bei|nahe|um)\s+([a-zäöü][a-zäöüß-]{3,})\b")


def written_small(text: str, is_town) -> str:
    """'wohnung in köln': a town all the same."""
    words = [w for w in _SMALL_PLACE.findall(text) if text == text.lower() and w[:4] not in ("mein", "dein", "eine", "unse", "dies", "ruhi")]
    return next((w.title() for w in words if is_town(w.title())), "")


def town_in(text: str) -> tuple[str, Point] | None:
    """The town a sentence names, if there is only one of that name. Nothing is asked outside."""
    small = written_small(text, at_town)
    text = re.sub(r"\bbei\s+\w+", "", text)  # "bei Siemens": large firms have postal codes of their own
    return next(((name, point) for name in (*places_in(text), small) if name and (point := at_town(name))), None)


_SUPPLIES = re.compile(r"\b(?:beliefer|versorg|ausstatt|statten)\w*\b", re.I)  # "Wir beliefern Cafés mit Waffeln": they do not have to have them


def demands(text: str) -> list[str]:
    """'mit Terrasse und veganem Essen', 'Python ist Pflicht', 'Anwalt für Mietrecht': in the user's own words."""
    out = [m[1] for m in _MUST.finditer(text)] + [m[1] for m in _LAW.finditer(text)]
    for m in _WITH.finditer(text) if not _SUPPLIES.search(text) else []:
        for part in re.split(r",|\bund\b|\boder\b|\bsowie\b", m[1]):
            part = re.sub(r"em (?=Essen\b|Frühstück\b)", "es ", _ARTICLE.sub("", part.strip()))
            if part and not _OF_SIZE.search(part) and len(part.split()) <= 3 and re.search(r"[A-ZÄÖÜ]", part):
                out.append(part)
    return list(dict.fromkeys(out))


_ASKS = set("ich suche eine einen ein stelle stellen job jobs arbeit gesucht als bitte".split())


def _only_a_title(text: str, town: str) -> str:
    """'Data Analyst Vollzeit in Berlin': nothing but a job title, what kind of job it is, and the town."""
    before = re.split(rf"\s+(?:in|bei|nahe|um|aus)\s+{re.escape(town)}\b", text)[0] if town else ""
    known = {fold(k)[:7] for k in EMPLOYMENT}
    words = [w for w in re.findall(r"[\w+#./-]+", before) if fold(w) not in _ASKS and fold(w)[:7] not in known]
    return " ".join(words) if before != text and 1 <= len(words) <= 4 and all(w[:1].isupper() for w in words) else ""


def instant_profile(text: str, mode: str, concept: str, is_town=lambda name: True) -> TargetProfile | None:
    """None if something necessary is unclear: then the language model has to read the description."""
    text, plan, low = text.strip(), get(concept, mode), fold(text)
    if mode == "audience" or len(text) > 600:
        return None
    named = places_in(text)
    named.sort(key=lambda p: not is_known_place(p))  # "Nachhilfe in Mathe in Lübeck": a map finds a Mathe too, somewhere
    town = next((p for p in named if is_town(p)), "") or written_small(text, is_town)
    job = mode == "job_application" and concept and not get(concept, mode).industries and "initiativ" not in concept
    titles = named_fields(text) if job else []
    titles = [x for x in titles if x != town and fold(x) not in {fold(k) for k in EMPLOYMENT}]
    me = re.search(r"\b[Ii]ch bin (?:gelernte[r]? |ausgebildete[r]? |examinierte[r]? )?([A-ZÄÖÜ][\w-]+)", text)
    if job and me and not re.match(r"Student|Schüler|Absolvent|Mutter|Vater|Rentner", me[1]):
        titles = [me[1], *titles]
    if job and not titles:
        titles = [m[1] for m in re.finditer(r"\bals ([A-ZÄÖÜ][\w-]{3,})", text) if fold(m[1]) not in {fold(k) for k in EMPLOYMENT}][:3]
        titles = titles or [x for x in [subject_in(text)] if x] or [x for x in [_only_a_title(text, town)] if x]
    open_data = set(plan.sources) - {"map"}  # there a place is enough
    if open_data:
        industries = trades_in(text, plan)
    else:
        industries = [] if job else (_places([], text, plan.industries) or usual_places(concept))
    industries = narrowed(industries, text, freely=mode == "inquiry")  # "italienisch" + Restaurant
    # no place at all is no riddle: the form is there at once and asks for it. "in Mitte" is one, there the language model reads
    if (named and not town) or not (titles if job else industries or open_data):
        return None
    if not job and not open_data and not _addressed(low) and not plan.industries and not usual_places(concept):
        return None
    wanted = [d for d in demands(text) if d != town and not _only_repeats(d, [town, *industries, *titles])]
    soft = [w for w in wanted if is_soft(w, low)]
    no = [_ARTICLE.sub("", m[1]) for m in _NOT.finditer(text)]
    must = [w for w in wanted if w not in soft]
    if not job:
        must += [f"Keine {x}" if x[:1].isupper() else f"Ohne {x}" for x in no]
        no = []
    if mode == "inquiry":
        must += seats(text, must)
        must += [d for d in diets_in(industries, text) if not any(fold(d)[:5] in fold(m) for m in [*must, *soft])]
    kind = employment_in(text) if job else ""
    km = re.search(r"(\d{1,3})\s*km\b", low)
    return TargetProfile(
        mode=mode,
        offer_summary=text,
        concept=concept,
        job_titles=titles,
        industries=industries,
        keywords=topics_in(text) if open_data else [],
        regions=[town] if town else [],
        must_have=list(dict.fromkeys([*must, *plan.must])),
        nice_to_have=[n for n in dict.fromkeys([*soft, *plan.nice]) if n not in must],
        exclusions=list(dict.fromkeys([*no, *plan.no])),
        employment_type=kind or plan.employment,
        radius_km=int(km[1]) if km else plan.radius or DEFAULT_RADIUS.get(mode, 25),
        remote_ok=bool(re.search(r"homeoffice|home office|remote|von zu hause", low)) and job,
        use_documents=mode == "job_application",
        max_results=40,
        max_drafts=5,
        **from_goal(plan),
    )
