"""The assistant: understands one sentence at a time, asks for what is missing, starts searches and works with the matches.

Rules read the sentence first; they answer at once and always the same way. Only what they do not understand goes to the language model, and it may
only choose from the same list of orders. It never makes up an answer: everything said about a match is taken from what was found."""

import json
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.spots import TRADES
from reachpilot.textmodel import TextModel, read_examples

Order = Literal[
    "help", "today", "new", "open", "near", "best", "tell", "write", "call", "compare", "fits", "misses", "state", "remind",
    "city", "tour", "cards", "place", "wider", "with", "all", "count", "price", "next", "ways", "none",
]  # fmt: skip


class Command(BaseModel):
    order: Order = "none"
    which: list[int] = Field(default_factory=list)  # places in the list, from 1
    km: float = 0
    place: str = ""
    words: str = ""  # a wish the matches should meet
    days: int = 0
    state: str = ""


ORDINALS = {
    "erste": 1, "zweite": 2, "dritte": 3, "vierte": 4, "fuenfte": 5, "sechste": 6, "siebte": 7, "achte": 8, "neunte": 9, "zehnte": 10,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
}  # fmt: skip
COUNTS = {"zwei": 2, "drei": 3, "vier": 4, "fuenf": 5, "sechs": 6, "two": 2, "three": 3, "four": 4, "five": 5, "beiden": 2, "both": 2}
SMALL = (
    COUNTS | dict.fromkeys(("ein", "einem", "einen", "eine", "einer", "one"), 1) | {"sieben": 7, "zehn": 10, "ten": 10, "zwanzig": 20, "fuenfzig": 50}
)
_COMMON = set("der die das und oder fuer von am im in an zum zur gmbh co kg ag cafe restaurant hotel praxis the and".split())
WEEKDAYS = ["montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"]


def is_wish(text: str) -> bool:
    """'Ich suche einen Maler' starts something new, 'schneller bitte' is about what is on the screen."""
    return bool(re.search(r"\b(?:such\w*|brauch\w*|benoetig\w*|gesucht|looking for|need|find)\b", fold(text)))


def number(word: str) -> float | None:
    if re.fullmatch(r"\d+(?:[.,]\d+)?", word):
        return float(word.replace(",", "."))
    return SMALL.get(word)


def which(text: str, names: list[str], last: int = 0) -> list[int]:
    """'den ersten drei', 'Nummer 4', 'die letzten zwei', 'Trattoria Sole': places in the list. last: the one the talk was about."""
    low = fold(text)
    many = len(names)
    n = "|".join(COUNTS)
    if m := re.search(rf"\b(?:ersten|besten|top|first|best)\s+(\d+|{n})\b", low) or re.search(rf"\b(\d+|{n})\s+(?:besten|ersten|best)\b", low):
        return list(range(1, min(int(number(m[1])), many) + 1))
    if m := re.search(rf"\b(?:letzten|last)\s+(\d+|{n})\b", low):
        return list(range(max(1, many - int(number(m[1])) + 1), many + 1))
    found = [int(m) for m in re.findall(r"\b(?:nummer|nr\.?|number|treffer|platz)\s*(\d+)\b", low)]
    found += [v for w in re.findall(r"[a-z]+", low) for k, v in ORDINALS.items() if w in (k, k + "n", k + "r", k + "s", k + "m")]
    if re.search(r"\b(?:letzten?|letzter|last)\b", low):
        found.append(many)
    for i, name in enumerate(names, 1):
        own = [w for w in re.findall(r"[a-z0-9]{3,}", fold(name)) if w not in _COMMON]
        if own and all(re.search(rf"\b{re.escape(w)}", low) for w in own[:2]):
            found.append(i)
    if not found and last and re.search(r"\b(?:er|ihn|ihm|den|der|die|dort|da|sie|ihnen|it|them|this|that)\b", low):
        found = [last]
    return [i for i in dict.fromkeys(found) if 1 <= i <= many]


def in_days(text: str, today: date | None = None) -> int:
    """'morgen', 'in drei Tagen', 'nächste Woche', 'am Freitag': how many days from now, or 0."""
    low, today = fold(text), today or date.today()
    if re.search(r"\buebermorgen\b", low):
        return 2
    if re.search(r"\b(?:morgen|tomorrow)\b", low):
        return 1
    if m := re.search(r"\bin\s+(\w+)\s+(tag|woche|day|week)", low):
        return int((number(m[1]) or 0) * (7 if m[2] in ("woche", "week") else 1))
    if re.search(r"\b(?:naechste woche|next week)\b", low):
        return 7
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", low):
            return (i - today.weekday() - 1) % 7 + 1
    return 0


_KM = re.compile(r"(\d+(?:[.,]\d+)?|\b(?:" + "|".join(SMALL) + r")\b)\s*(km|kilometer|meter|m\b)")
_NEW = re.compile(r"\b(?:neue suche|von vorn|neu anfangen|etwas anderes|was anderes|new search|start over)\b")
_ONLY = re.compile(r"\b(?:nur|only|bloss|lieber|welche|which|wer|gibt es|haben|hat|has|mit|with)\b")
RULES: list[tuple[Order, str]] = [  # the first that fits counts
    ("help", r"\b(?:was kannst du|hilfe$|help$|was geht|what can you)"),
    ("today", r"\b(?:was steht (?:heute )?an|heute an(?:steht)?|meine aufgaben|to ?do|what is up today)\b"),
    ("ways", r"\b(?:ander\w* wege?|weitere wege|wie (?:komme|kriege|erreiche) ich(?!.* zu allen)|(?:ander\w*|noch) (?:eine )?ideen?|"
             r"(?:antworte[tn]?|melde[tn]? sich|geantwortet|gemeldet) (?:mir )?nicht|nicht (?:geantwortet|gemeldet)|"
             r"keine (?:antwort|reaktion|rueckmeldung)|was (?:kann|soll) ich (?:noch|sonst|jetzt)|"
             r"other ways?|another way|how (?:do|can) i reach|no (?:answer|reply)|not (?:answered|replied))\b"),
    ("remind", r"\b(?:erinner\w*|bescheid|remind)\b"),
    ("tour", r"\b(?:besuchsrunde|besuchsroute|route|rundgang|vorbeigehen|vorbeifahren|besuchen|abfahren|abklappern|zu allen|round of visits)\b"),
    ("city", r"\b(?:3d|3 d|drei d|flieg\w*|rundflug|fly|stadt zeigen|zeig\w* (?:mir )?die (?:echte )?stadt|auf der karte|"
             r"in der stadt|von oben|bring mich|take me)\b"),
    ("cards", r"\b(?:durchblaetter\w*|kartenstapel|karten durch\w*|der reihe nach|nacheinander|einzeln|one by one|swipe|wischen)\b"),
    ("compare", r"\b(?:vergleich\w*|gegenueber\w*|nebeneinander|compare|side by side)\b"),
    (
        "state",
        r"\b(?:hat|haben|habe|has|have)\b.*"
        r"\b(?:zugesagt|abgesagt|(?:ja|nein|yes|no) (?:gesagt|said)|geantwortet|angerufen|angeschrieben|geschrieben|kontaktiert|"
        r"accepted|declined|replied)\b",
    ),
    ("misses", r"\b(?:passt nicht|passen nicht|gefaellt mir nicht|gefallen mir nicht|weg damit|streich\w*|bloed|doof|schlecht|"
               r"haesslich|does not fit|dont like|ugly)\b"),
    ("fits", r"\b(?:passt(?: gut| super| perfekt)?|passen|gefaellt mir|gefallen mir|merk\w* dir|sieht gut aus|klingt gut|"
             r"super|toll|fits|like|looks (?:good|great))\b"),
    ("price", r"\b(?:guenstig\w*|billig\w*|preis\w*|kostet|kosten|teuer|cheap\w*|expensive|price\w*)\b"),
    ("write", r"\b(?:schreib\w*|anschreiben|anfragen|frag\w* .* an|brief\w*|nachricht\w*|mail\w*|melde dich|kontaktier\w*|write|contact|letter)\b"),
    ("call", r"\b(?:anruf\w*|ruf\w*|telefon\w*|reden|sprechen mit|call|talk to)\b"),
    ("wider", r"\b(?:groesser\w* umkreis|umkreis|weiter weg|weiter suchen|weitere\w* umgebung|mehr treffer|wider|larger area)\b"),
    ("open", r"\b(?:geoeffnet\w*|offen(?:e[nrs]?)?|auf haben|noch auf|gerade auf|jetzt noch|open)\b"),
    ("near", r"\b(?:naeh\w*|nahe\w*|naechstgelegen\w*|weniger als|hoechstens|maximal|bis zu|unter|entfern\w*|zu weit|near\w*|closest)\b"),
    ("count", r"\b(?:wie viele|how many)\b"),
    ("best", r"\b(?:beste\w*|empfiehl\w*|empfehl\w*|wuerdest du|best|recommend)\b"),
    ("tell", r"\b(?:erzaehl\w*|mehr ueber|mehr zu|warum|wieso|details|was macht|wer ist|tell me|why|about)\b"),
    ("all", r"\b(?:alle zeigen|zeig\w* (?:mir )?(?:wieder )?alle|wieder alle|filter weg|liste (?:wieder )?komplett|show all)\b"),
    ("next", r"^(?:der |den )?(?:naechste\w*|weiter|next)\b|\bder danach\b"),
]  # fmt: skip


def command(text: str, names: list[str], last: int = 0) -> Command:
    """What to do with the matches on the screen. 'none' if no rule fits."""
    low = re.sub(r"[^\w\s.,]", " ", fold(text)).strip(" .")
    low = re.sub(r"\s+", " ", low)
    if _NEW.search(low):
        return Command(order="new")
    order = next((name for name, pattern in RULES if re.search(pattern, low)), "none")
    out = Command(order=order, which=which(text, names, last), days=in_days(text))
    if m := _KM.search(low):
        out.km = (number(m[1]) or 0) / (1000 if m[2].startswith("m") else 1)
        if order in ("none", "open", "near"):
            out.order = "near"
    if order == "wider" and re.search(r"\bim umkreis\b", low) and _ONLY.search(low):
        out.order = "near"
    if order == "state":
        said = re.search(r"zugesagt|accepted", low) and "won" or re.search(r"abgesagt|declined", low) and "lost"
        out.state = said or (re.search(r"geantwortet|replied", low) and "answered") or "contacted"
    if out.order in ("none", "near", "tell", "best") and not out.km:
        elsewhere = re.search(
            r"(?:such\w*|probier\w*|lieber|stattdessen|instead|search)\b.*\b(?:in|bei|um)\s+"
            r"([A-ZÄÖÜ][\wäöüß-]+(?: (?:am|an der|im) [\wäöüß]+)?)",
            text,
        )
        if elsewhere and not re.search(r"\b(?:ich|wir|i|we)\b", low):
            return Command(order="place", place=elsewhere[1])
    if out.order in ("none", "count") and (wish := wanted(text)):
        out.order, out.words = "with", wish
    if out.order == "none" and len(low.split()) < 5 and which(text, names):  # "den zweiten bitte"; longer sentences want something else
        out.order = "tell"
    return out


_WISH = re.compile(
    r"(?:\b[Nn]ur (?:die |solche |welche )?(?:mit |die )?|"
    r"\b[Ww]elche\w* (?:davon |von denen )?(?:hat|haben|bieten|bietet|ist|sind|macht|machen)\s+(?:einen? )?|"
    r"\b[Ww]er (?:hat|bietet|macht|ist)\s+(?:einen? )?|\b[Gg]ibt es (?:einen? |welche )?(?:mit )?|\b[Hh]at (?:jemand|einer|eine)\s+(?:einen? )?|"
    r"\b(?:[Oo]nly|[Ww]hich ones? (?:have|has|are)|with)\s+(?:an? )?)(.+?)\s*(?:haben|hat|bieten|bietet|anbieten|sind|ist)?\s*[?.!]*$"
)


def wanted(text: str) -> str:
    """'Welche haben Parkplätze?' -> 'Parkplätze'"""
    m = _WISH.search(text.strip())
    words = re.sub(r"^(?:mit|die|eine?n?|auch)\s+", "", m[1].strip(" ,")) if m else ""
    return words if 2 < len(words) <= 60 else ""


TAGS = [  # what mappers note in a word, and how people ask for it
    (r"terrass|draussen|biergarten|outdoor", "outdoor_seating", "Außenplätze", "outdoor seating"),
    (r"rollstuhl|barrierefrei|wheelchair", "wheelchair", "barrierefrei", "wheelchair access"),
    (r"vegan", "diet:vegan", "veganes Essen", "vegan food"),
    (r"vegetar", "diet:vegetarian", "vegetarisches Essen", "vegetarian food"),
    (r"wlan|wifi|internet", "internet_access", "WLAN", "Wi-Fi"),
    (r"karte zahlen|kartenzahlung|card", "payment:cards", "Kartenzahlung", "card payment"),
    (r"mitnehmen|takeaway", "takeaway", "zum Mitnehmen", "takeaway"),
    (r"liefer|deliver", "delivery", "Lieferung", "delivery"),
]
_NO = {"no", "none", "", "limited"}


def proof(o: dict, raw: dict, words: str, i: int = 0) -> str:
    """The words that show this match has it, taken from its website or from the map. Empty if nothing says so."""
    low = fold(words)
    for pattern, tag, german, english in TAGS:
        if re.search(pattern, low) and str(raw.get(tag, "")).lower() not in _NO:
            return (f"Karte: {german}", f"Map: {english}")[i]
    stems = [w[: max(5, len(w) - 2)] for w in re.findall(r"[a-z0-9]{4,}", low) if w not in ("haben", "bieten", "sind", "eine", "einen", "auch")]
    if not stems:
        return ""
    facts = o.get("facts") or {}
    texts = [k.get("evidence", "") for k in (o.get("fit") or {}).get("criteria", []) if k.get("verdict") in ("yes", "likely")]
    texts += [*facts.get("products_or_services", []), *facts.get("relevant_quotes", []), *(o.get("why") or [])]
    texts += [o.get("about") or "", o.get("title") or "", o["name"]]
    texts += [str(raw.get(k, "")) for k in ("cuisine", "description", "service", "speciality", "healthcare:speciality")]
    found = next((t for t in texts if t and all(s in fold(t) for s in stems)), "")
    return re.sub(r"^(?:Über sich selbst|Auf der Website|Im Angebot): ", "", found).strip(" „“")[:140]


def practice(text: str) -> str:
    """'Ich will das Vorstellungsgespräch üben' -> 'interview'. Empty if nobody wants to practise."""
    low = fold(text)
    if not re.search(r"\b(?:ueben|uebe|uebung|trainier\w*|durchspiel\w*|practise|practice|rehearse)\b", low):
        return ""
    kinds = {"interview": r"vorstellung|bewerbungsgespr|interview", "price": r"verhandl|preis|negotiat", "complaint": r"reklam|beschwer|complain"}
    kinds["call"] = r"anruf|telefon|gespraech|call|phone|talk"
    return next((k for k, words in kinds.items() if re.search(words, low)), "")


def opening(text: str) -> str:
    """'Wo in Freiburg fehlt noch ein Café?' -> 'cafe', the key of a trade in spots.py."""
    low = fold(text)
    asks = re.search(r"\bwo\b.*\b(?:fehl\w*|eroeffn\w*|aufmach\w*|lohnt)|\bwhere\b.*\b(?:missing|open)\b|\bstandort\b|\bbeste ecke\b", low)
    if not asks:
        return ""
    names = {
        key: [fold(w) for name in t.name for w in re.findall(r"[^\W\d_]{3,}", name) if w.lower() not in ("oder", "shop", "practice")]
        for key, t in TRADES.items()
    }
    return next((key for key, words in names.items() if any(re.search(rf"\b{re.escape(w[:6])}", low) for w in words)), "")


CHANGES = {  # orders that start or change something, and a sentence that says so clearly
    "wider": ("Größerer Umkreis", "Larger area"), "place": ("Such woanders", "Search elsewhere"), "fits": ("Passt gut", "It fits"),
    "misses": ("Passt nicht", "Does not fit"), "state": ("Hat geantwortet", "Has replied"), "remind": ("Erinnere mich", "Remind me"),
    "write": ("Schreib ihnen", "Write to them"),
}  # fmt: skip


def after_new(text: str) -> str:
    """'Vergiss das, ich brauche doch einen Zahnarzt' -> 'ich brauche doch einen Zahnarzt'"""
    return re.sub(
        r"(?i)^\W*(?:neue suche|von vorn|vergiss (?:das|es)|nein|stopp|jetzt|new search|forget it|start over)\b[\s,.:!-]*", "", text
    ).strip()


@lru_cache(maxsize=1)
def model() -> TextModel:
    return TextModel(read_examples(Path(__file__).parent / "orders.txt"))


def guess(text: str, names: list[str]) -> tuple[Command, bool]:
    """What the small model of the app takes it for, and whether it is sure. It has learned from orders.txt and answers in milliseconds."""
    numbers = rf"\b(?:{'|'.join(ORDINALS)})\w?\b|\b\d+\b"
    (order, best), (_, second) = model().rank(re.sub(numbers, " ", fold(text)))[:2]
    wish = wanted(text) or text.strip(" ?!.") if order == "with" else ""
    return Command(order=order, which=which(text, names), words=wish[:60], days=in_days(text)), best > -0.45 and best - second > 0.12


class Reading(BaseModel):
    order: Order = Field(description="The one order that does what the person wants. none if nothing fits.")
    numbers: list[int] = Field(default_factory=list, description="Numbers of the matches meant. Empty if no single one is meant.")
    wish: str = Field("", description="Only for order 'with': the property asked for, one to three words, in the person's own words.")


MEANINGS = """open: only those that are open now ("hat da noch jemand auf?")
near: the closest ones, or not so far away ("das ist mir zu weit")
best: which one is recommended ("wen soll ich nehmen?")
tell: more about one match ("was machen die genau?")
write: prepare a message ("frag mal bei denen an")
call: phone them ("ich will mit denen reden")
compare: side by side
fits: the person likes a match ("der gefällt mir")
misses: the person does not like a match ("der ist nichts für mich")
state: a match has answered, said yes or no, or was contacted
remind: remind me later
city: show the town from above, in 3D
tour: plan a trip to visit them
cards: go through them one by one
wider: search in a larger area ("gibt es weiter weg noch welche?")
place: search in another town
with: only those that have or offer something ("ich brauche jemanden, der Türkisch spricht": wish "Türkisch")
price: what it costs ("das kann ich mir nicht leisten")
all: show the whole list again
count: how many there are
next: the next one
today: what is due today
new: something completely different, with no relation to this list
none: nothing of this"""


def read(text: str, names: list[str], llm: LLMProvider) -> Command:
    """Second look by the language model. It can only pick an order, and numbers that exist."""
    system = f"An app shows a list of matches. A person says something. Choose the order that does what they want.\n{MEANINGS}\n\nMatches:\n"
    system += "\n".join(f"{i}. {n}" for i, n in enumerate(names[:15], 1))
    try:
        r = llm.complete(system, f"Person: {text.strip()}", Reading)
    except LLMError:
        return Command()
    said = fold(text)
    wish = r.wish if r.order == "with" and r.wish and all(w[:5] in said for w in re.findall(r"[a-z0-9]{4,}", fold(r.wish))) else ""
    if r.order == "with" and not wish:
        return Command()
    named = which(text, names)  # numbers are read by the rules; the model may not guess them
    return Command(order=r.order, which=named, words=wish, days=in_days(text))


_WHEN = re.compile(
    r"\b((?:am|ab|im|Ende|Anfang|Mitte|nächsten?|kommenden?)\s+(?:\d{1,2}\.\s*)?"
    r"(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|Frühjahr|Sommer|Herbst|Winter|Monat|Jahr)(?:\s+20\d\d)?)"
)


def when(text: str) -> str:
    m = _WHEN.search(text)
    return m[1] if m else ""


def due_date(days: int, today: date | None = None) -> date:
    return (today or date.today()) + timedelta(days=days)


def raw_of(org) -> dict:
    return json.loads(org.raw_json or "{}")
