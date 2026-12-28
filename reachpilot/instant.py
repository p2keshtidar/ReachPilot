"""Fills the form from the description without a language model, so that it is there at once.

Only when place and kind are clear. Otherwise the language model reads the description as before, and in both cases it adds
suggestions to the form while the user is already looking at it."""

import re

from reachpilot.choices import Choice, questions_of
from reachpilot.concepts import Concept, get, usual_places
from reachpilot.embed import fold
from reachpilot.food import called, diets_in, is_diet, is_food_word, kitchen_of, kitchens_in, narrowed
from reachpilot.geo import Point, at_town, is_known_place
from reachpilot.intent import by_place, place_in
from reachpilot.named import Asked, asked, family, has_to_show, is_filler, leaving, with_district
from reachpilot.named import town_in as town_of_request
from reachpilot.profile import (
    DEFAULT_RADIUS,
    EMPLOYMENT,
    KINDS,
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
from reachpilot.short import in_short
from reachpilot.spelling import mended
from reachpilot.supplies import sold
from reachpilot.times import times_in, without_times
from reachpilot.told import told

_PLACE = re.compile(
    r"\b(?:in|aus|bei|um|Raum|nahe|nach|von)\s+((?:Bad |Sankt |St\. )?[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)*(?!\w)"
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
_SPEAKS = re.compile(
    r"^(\w{3,}isch)(?:sprachig)?(?:e[nrsm]?)? (?:Fahrlehrer\w*|Lehrer\w*|Personal|Team|Arzt|Ärzt\w+|Mitarbeiter\w*|Betreuung|Beratung|Berater\w*)$"
)
_BROUGHT = re.compile(r"\b(?:liefern lassen|nach hause|geliefert|lieferservice|lieferdienst|bringdienst|bestellen und liefern)\b")
_APPOINTMENT = re.compile(r"(?:Termin|Voranmeldung|Anmeldung|Terminvereinbarung)", re.I)  # "Friseur ohne Termin" is something a place offers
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


def family_of(industries: list[str]) -> set[str]:
    return {family(i) for i in industries}


PROVIDES = {"offers", "advisor", "appointment", "venue", "housing", "suppliers", "places"}  # goals where the match has what the user asks for
VISITED = {"food", "shop", "health", "rental", "fun", "culture", "sport", "pets", "social", "school", "course"}  # people go there: hours count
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
    words = [w for w in re.findall(r"[\w+#./-]+", before) if fold(w) not in _ASKS and not any(k in fold(w) for k in known)]
    return " ".join(words) if before != text and 1 <= len(words) <= 4 and all(w[:1].isupper() for w in words) else ""


def _titles_in(text: str, town: str) -> list[str]:
    """What kind of job somebody looks for, in their own words."""
    kinds_of_job = {fold(k) for k in EMPLOYMENT}
    titles = [x for x in named_fields(text) if x != town and fold(x) not in kinds_of_job]
    me = re.search(r"\b[Ii]ch bin (?:gelernte[r]? |ausgebildete[r]? |examinierte[r]? )?([A-ZÄÖÜ][\w-]+)", text)
    if me and not re.match(r"Student|Schüler|Absolvent|Mutter|Vater|Rentner", me[1]):
        titles = [me[1], *titles]
    if not titles:
        titles = [m[1] for m in re.finditer(r"\bals ([A-ZÄÖÜ][\w-]{3,})", text) if fold(m[1]) not in kinds_of_job][:3]
    return titles or [x for x in [subject_in(text)] if x] or [x for x in [_only_a_title(text, town)] if x]


_THINGS = re.compile(r"eigene-produkte|kunst-ausstellen|als-kuenstler|verlag-oder-buehne|haendler-und-vertrieb")  # there the match deals in the same
_MAKES = re.compile(
    r"\b(?:[Ii]ch|[Ww]ir)\s+(?:male|malen|zeichne|zeichnen|töpfere|töpfern|stricke|nähe|nähen|häkle|fotografiere|drechsle|schnitze|mache|machen|stelle|stellen|"
    r"verkaufe|verkaufen|vertreibe|vertreiben|produziere|produzieren|fertige|fertigen|backe|backen|koche|kochen|brenne|brennen|braue|brauen|röste|rösten)\s+"
    r"(?:\w+e[nrsm]?\s+){0,2}([A-ZÄÖÜ][\wäöüß-]{2,})"
)
_MINE = re.compile(r"\b(?:[Mm]ein|[Uu]nser)\w*\s+(?:\w+e[nrsm]?\s+){0,2}([A-ZÄÖÜ][\wäöüß-]{2,})")
_BAND = re.compile(r"(band|chor|duo|trio|quartett|ensemble|orchester|gruppe|kapelle)$", re.I)


_MADE = re.compile(
    r"\b[Hh]aben?\s+(?:(?:ein|mein|unser|zwei|drei|mehrere)\w*\s+)?(?:[a-zäöüß]+\s+)?([A-ZÄÖÜ][\wäöüß-]+)\s+"
    r"(?:geschrieben|gemalt|gezeichnet|gedichtet|komponiert|verfasst|gedreht)"
)


def own_things(text: str) -> list[str]:
    """'Ich imkere und suche Läden für meinen Honig', 'Wir stellen Hundefutter her', 'Unsere Jazzband': who deals in the same comes first."""
    found = [m[1] for p in (_MAKES, _MINE, _MADE) for m in p.finditer(text)]
    plain = [_BAND.sub("", w).rstrip("-") or w for w in found]
    return [w for w in dict.fromkeys(plain) if len(w) > 2 and not is_filler(w) and not is_known_word(w)][:2]


_HOURS_OF_WORK = re.compile(r"nacht(?:dienst|schicht|arbeit)|schicht|wochenend|bereitschaft|rufbereit|reisetaetig|ueberstunden|akkord", re.I)
_AT_WORK = {  # what somebody wants from a job apart from the work itself, and how it is called in the posting
    "Homeoffice": r"home.?office|remote|von zu hause",
    "Wochenende": r"\b(?:am|an) (?:den )?wochenende|samstags|sonntags",
    "Quereinsteiger": r"quereinst|ohne (?:erfahrung|ausbildung|vorkenntnisse)|ungelernt",
}


_PURPOSE = re.compile(r"\bfür (?:(?:unser|ein|mein|d)\w* )?(?:[a-zäöüß]\w+e[nrs]? )?[A-ZÄÖÜ][\wäöüß-]+")
_HOME = r"(?:homeoffice|home office|remote|von zu hause)"
_ANYWHERE = re.compile(
    rf"\b(?:nur|komplett|rein|voll|100 ?%|ausschliesslich|oder|auch|deutschlandweit|bundesweit|ganz deutschland)\b[^.;!?]{{0,12}}{_HOME}|"
    rf"{_HOME}[^.;!?]{{0,12}}(?:deutschlandweit|bundesweit|egal wo|ueberall)"
)


def from_anywhere(low: str, town: str) -> bool:
    """'In Kassel, gern Homeoffice' looks for a job in Kassel. Only 'oder komplett remote' or no town at all means any place in the country."""
    return bool(re.search(_AT_WORK["Homeoffice"], low)) and (not town or bool(_ANYWHERE.search(low)))


# "Wasserhahn tropft": whoever tells what has happened sets no conditions. Any plumber will do, and one who names the tap comes first.
_TROUBLE = re.compile(
    r"\b(?:kaputt\w*|defekt\w*|tropft|leckt|verstopft\w*|undicht\w*|ausgefallen|klemmt|gerissen\w*|gebrochen\w*|geplatzt\w*|beschaedigt\w*|geblieben|"
    r"umgestuerzt\w*|umgefallen\w*|ausgesperrt|ueberflutet\w*|unter wasser|laeuft (?:nicht|ueber|aus)|tut weh|schmerz\w*|\w+schmerzen|krank|fieber|"
    r"quietsch\w*|klappert|wackelt|pfeift|stinkt|leer|abgebrochen\w*|zerkratzt\w*|eingeschlagen\w*|gesprungen\w*|gestohlen\w*|geklaut|gestorben|"
    r"verstorben|vergessen|verpasst|verwildert|durchgesessen|beule\w*|zahlt kein\w*|"
    r"(?:springt|startet|geht|funktioniert|heizt|laedt|zahlt|reagiert|kuehlt|dreht|wird|schliesst)\b[^.,]{0,40}\bnicht|nicht mehr|"
    r"(?:kuendigung|mahnung|abmahnung|bussgeld\w*|unfall)\b[^.,]{0,20}\b(?:bekommen|erhalten|gehabt))\b"
)
_URGENT = re.compile(
    r"\b(?:ausgefallen|ausgesperrt|ueberflutet|unter wasser|laeuft (?:ueber|aus)|rohrbruch|geplatzt|stromausfall|dringend|sofort|notfall)\b"
)


def _needs(text: str, plan: Concept, mode: str, town: str, named: list[str], wish: Asked) -> tuple[list[str], list[str], list[str]]:
    """What a match has to show, what would be nice, and what must not be. named: the kinds of places or the job titles, which are no wishes."""
    said = [re.sub(rf"\s+{re.escape(town)}$", "", d) if town else d for d in demands(text)]  # "mit Lieferung Mainz"
    said = [_SPEAKS.sub(r"\1", d) for d in said]  # "mit russischem Fahrlehrer"
    wanted = [d for d in said if d != town and not _only_repeats(d, [town, *named]) and not is_filler(d)]
    soft = [w for w in wanted if is_soft(w, fold(text))]
    must = [w for w in wanted if w not in soft]
    # "Zug verpasst, brauche ein Hotel": only the half that tells the trouble sets no conditions
    trouble = [c for c in re.split(r"[,.;]|\bweil\b|\bdenn\b", fold(text)) if mode == "inquiry" and _TROUBLE.search(c)]
    no = [_ARTICLE.sub("", m[1]) for m in _NOT.finditer(text) if not any(fold(m[0]) in c for c in trouble)]  # "Mein Chef zahlt kein Gehalt"
    if mode == "inquiry" and any(_APPOINTMENT.match(x) for x in no):
        no, must = [x for x in no if not _APPOINTMENT.match(x)], [*must, "Besuch ohne Termin"]
    for detail in wish.details:  # "Zahnarzt für Angstpatienten": every word that is left says what a good match has to show
        if is_food_word(detail) and any(kitchen_of(i) for i in named):
            continue
        whole = fold(detail)[: max(5, len(detail) - 3)]
        only_the_kind = len(named) == 1 and fold(named[0]).startswith(whole) and not has_to_show(named[0])
        if only_the_kind or any(fold(detail)[:5] in fold(k) for k in [*must, *soft, *plan.must]):
            continue
        whose = "raum-finden" in plan.id and re.search(rf"\bfuer (?:\w+ ){{0,2}}{re.escape(fold(detail))}", fold(text))
        # any plumber mends a tap, but not every repair shop a phone
        broken = any(fold(detail) in c for c in trouble) and not any(has_to_show(k) for k in named)
        if whose or broken or named == ["Wertstoffhof"] or "wohnung-verkaufen" in plan.id:
            soft.append(detail)  # a house need not name the choir that rehearses there, and a recycling centre seldom lists what it takes
        elif plan.base in PROVIDES and mode == "inquiry":
            must += [] if is_diet(detail) and diets_in(named, text) else [detail]
        elif detail in wish.beside and mode == "inquiry":
            must.append(detail)
        elif plan.from_map or plan.base in ("partners", "investors", "sponsors"):
            soft.append(detail)
    soft += [w for w in [*wish.soft, *wish.others, *(own_things(text) if _THINGS.search(plan.id) else [])] if w not in soft]
    if "handwerker-finden" in plan.id and _URGENT.search(fold(text)) and not any("notdienst" in fold(w) for w in must):
        soft.append("Notdienst")
    if "abschlussarbeit" in plan.id:  # what it is called says nothing that the goal does not say, its subject decides
        soft = [w for w in soft if not re.match(r"(?:master|bachelor|abschluss|diplom)(?:arbeit|thesis)|thesis", fold(w))] or soft
    if mode == "sales" and len(named) == 1 and has_to_show(named[0]):  # the map does not say of every school that it is a primary school
        soft.insert(0, named[0])
    if mode == "job_application" and not plan.from_map:
        soft += [name for name, pattern in _AT_WORK.items() if re.search(pattern, fold(text))]
        must += [f"Ohne {x}" for x in no if _HOURS_OF_WORK.search(fold(x))]
    return must, soft, no


def _root(verb: str) -> str:
    """'laufe' and 'Laufen' are the same."""
    return re.sub(r"(?:en|est|et|e|n|t)$", "", fold(verb))


def _answered(text: str, plan: Concept, named: list[str]) -> tuple[list[str], list[str], list[str], list[str]]:
    """In a matter of the user's own only what the questions of the goal know counts: kinds of places, what they have to show, what would be
    nice, and what the message says."""
    doing = {_root(w) for w in re.findall(r"\b[a-zäöüß]{4,}\b", text)}  # small letters only: "nähe" sews, "in der Nähe" does not
    chosen, must, soft, brought, lines = [], list(plan.must), [], [], []
    usual = plan.industries or usual_places(plan.id)
    named = [] if {*named} == {*usual} else named

    def names(c: Choice, kind: bool) -> bool:
        if kind and c.label == c.word:
            return c.word in named
        verb = c.label if re.search(r"(?:en|rn|ln)$", c.label) else ""
        return c.word in named or bool(told(c.label, text) or told(c.word, text)) or bool(verb and _root(verb) in doing)

    for q in questions_of(plan.id, plan.mode):
        found = [c for c in q.choices if names(c, q.how == "kind")]
        words = [c.word for c in found]
        chosen += words if q.how == "kind" else []
        soft += words if q.how == "nice" else []
        must += [" oder ".join(words)] if words and q.how == "any" else words if q.how in ("all", "one") else []
        lines += [q.line(", ".join(c.label for c in found))] if found and q.how == "about" else []
        brought += [k for c in found for k in c.kinds]
    return list(dict.fromkeys(chosen or [*usual, *brought])), list(dict.fromkeys(must)), list(dict.fromkeys(soft)), lines


def instant_profile(text: str, mode: str, concept: str, is_town=lambda name: True, is_district=None) -> TargetProfile | None:
    """None if something necessary is unclear: then the language model has to read the description. is_district: asks the map whether the second
    word lies in the first, 'Berlin Neukölln'."""
    typed, plan = text.strip(), get(concept, mode)
    if mode == "audience" or len(typed) > 600:
        return None
    text = mended(typed) if mode == "job_application" else in_short(typed)  # a job is called "Facharzt für Orthopädie"
    low = fold(text)
    named = places_in(text)
    named.sort(key=lambda p: not is_known_place(p))  # "Nachhilfe in Mathe in Lübeck": a map finds a Mathe too, somewhere
    town = leaving(text, is_town) or next((p for p in named if is_town(p)), "") or written_small(text, is_town) or town_of_request(text, is_town)
    town = with_district(text, town, is_district) if town and is_district else town
    job = mode == "job_application" and concept and not plan.industries and not plan.from_map and "initiativ" not in concept
    titles = _titles_in(text, town) if job else []
    open_data = set(plan.sources) - {"map"}  # there a place is enough
    if open_data:
        industries = trades_in(text, plan)
    else:
        place = _PURPOSE.sub(" ", text) if "raum-finden" in concept else text  # a hall for volleyball is no volleyball club
        industries = [] if job else (_places([], place, plan.industries) or usual_places(concept))
        if mode == "inquiry" and plan.industries and family_of(industries).isdisjoint(family_of(plan.industries)):
            industries = plan.industries  # "Beratung für Druckerei" looks for a consultant
    when = ""
    visited = plan.base in PROVIDES - {"venue", "housing", "suppliers"} or re.search(r"tisch-reserv|ausflug", concept)
    if mode == "inquiry" and visited and not plan.own_matter:
        when = times_in(text, visit=bool(family_of(industries) & VISITED))
        text = without_times(text) if when else text  # "mit Terrasse sonntags offen" asks for a terrace and for the time
    wish = Asked()
    if (mode == "inquiry" or plan.from_map) and not open_data:
        one_thing = not re.search(r" und | oder |,", plan.micro[0])  # "Kleidung und Teppiche": which of the two is worth knowing
        place = place_in(text) if by_place(text).split("--")[0] == concept.split("--")[0] else ""  # "Polizei in Kassel" chose this goal
        place = place if mode == "inquiry" else None
        wish = asked(text, plan.industries or _addressed(low), town, [*plan.goal, *(plan.micro if one_thing else ()), *plan.must], place)
    if "raum-finden" in concept and wish.kinds == ["Eventlocation"] and re.search(r"\beinen (?:raum|saal) fuer", low):
        wish.kinds = plan.industries  # a club that meets every week looks for a parish hall and not for a location
    industries = narrowed(wish.kinds or industries, text, freely=mode == "inquiry")  # "italienisch" + Restaurant
    if job and not titles:
        left = asked(text, [], town, [*EMPLOYMENT, *KINDS, *plan.goal, *plan.micro]).details
        titles = [d for d in left if fold(d) not in map(fold, EMPLOYMENT)][:2]
    both: list[str] = []
    if "Catering" in industries and (kitchens := kitchens_in(text)):  # a Persian restaurant that caters is as good as a Persian caterer
        industries += [called(k, "Restaurant") for k in kitchens]
        both = [*(k.word for k in kitchens), "Catering"]
    # no place at all is no riddle: the form is there at once and asks for it. "in Mitte" is one, there the language model reads
    # and where the form asks "Wer soll testen?" itself, a guess of the language model would only cost ten seconds
    asks = any(q.how == "kind" for q in questions_of(concept, mode))
    if (named and not town) or not (titles if job else industries or open_data or asks):
        return None
    if not (job or open_data or asks or _addressed(low) or plan.industries or usual_places(concept) or wish.kinds):
        return None
    lines: list[str] = []
    if plan.own_matter:
        industries, must, soft, lines = _answered(text, plan, wish.named or industries)
        no, when = [], ""
    else:
        must, soft, no = _needs(text, plan, mode, town, [*industries, *titles], wish)
    if not job:
        must += [f"Keine {x}" if x[:1].isupper() else f"Ohne {x}" for x in no]
        no = []
    must += both
    # "Uhrmacher in Mainz": whoever names the trade and no damage wants the shop, and need not see the word "Reparatur" there
    # and "Uhrenreparatur" says it already
    own = plan.must
    if wish.kinds and own == ["Reparatur"] and (not (_TROUBLE.search(low) or "repar" in low) or any("repar" in fold(m) for m in must)):
        own = []
    if mode == "inquiry" and not plan.own_matter:
        if plan.base in PROVIDES and _BROUGHT.search(low) and not any("iefer" in m for m in must):
            must.append("Lieferung")
        must += [when] if when else []
        must += seats(text, must)
        must += [d for d in diets_in(industries, text) if not any(fold(d)[:5] in fold(m) for m in [*must, *soft])]
    kind = employment_in(text) if job else ""
    supply = sold(text) if open_data == {"awards"} and plan.base == "clients" else ""
    km = re.search(r"(\d{1,3})\s*km\b", low)
    topics = topics_in(text) if open_data else []
    if not topics and {"calls", "research"} & open_data:
        topics = asked(text, [], town, [*plan.goal, *plan.micro]).details[:2]
        must += topics if "research" in open_data and mode == "inquiry" else []  # a university nearby is no partner for batteries yet
    return TargetProfile(
        mode=mode,
        offer_summary=typed,
        concept=concept,
        job_titles=titles,
        industries=[] if supply else industries,
        supply=supply,
        keywords=topics,
        regions=[town] if town else [],
        must_have=list(dict.fromkeys([*must, *own])),
        nice_to_have=[n for n in dict.fromkeys([*soft, *plan.nice]) if n not in must],
        exclusions=list(dict.fromkeys([*no, *plan.no])),
        details="\n".join(lines),
        employment_type=kind or plan.employment,
        radius_km=int(km[1]) if km else plan.radius or DEFAULT_RADIUS.get(mode, 25),
        remote_ok=bool(job) and from_anywhere(low, town),
        use_documents=mode == "job_application",
        max_results=40,
        max_drafts=5,
        **from_goal(plan),
    )
