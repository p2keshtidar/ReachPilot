"""Checks one organisation against the user's criteria. Every yes/no needs a quote that really is in the text."""

import html
import re
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.articles import SENTENCE
from reachpilot.embed import Embedder, fold
from reachpilot.employers import MOST_STAFF, PUBLIC_WISH, is_corporation, is_public_body, staff_in
from reachpilot.facts import denied, on_map
from reachpilot.llm.base import LLMProvider
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import AGENCY_WISH, Candidate
from reachpilot.sources.exact import CLUB
from reachpilot.times import is_time, open_then
from reachpilot.told import forbidden, how_often, is_negated, told

MIN_QUOTE = 4
TAGS = ("cuisine", "description", "operator", "brand")  # OpenStreetMap facts worth reading
ANYBODY = {"Einzelhandel", "Handwerk", "Verein"}  # kinds so general that belonging to them says nothing
UNKNOWN_SHARE = 0.35  # an unproven criterion counts a little, a proven one fully
ONCE = 0.75  # a need the website mentions a single time; a museum about railways names them again and again
WAY = 0.35  # what the longest way takes off: half of it at the edge of the area
INSTEAD = 0.8  # somebody who offers it among other things stands behind the place that is nothing else
OWN_WISH = 0.15  # what the wishes in the user's own words add: "am liebsten vegane Küche"
USUAL_WISH = 0.05  # what is missing if nothing shows that is good to have for everybody


class Check(BaseModel):
    number: int = Field(description="Number of the criterion.")
    evidence: str = Field(default="", description="Exact quote from the text that proves the verdict, or empty.")
    verdict: Literal["yes", "no", "unknown"]


Match = Literal["exact", "related", "different"]
RELEVANCE = {"exact": 1.0, "related": 0.6, "different": 0.15}  # small models judge words far better than numbers


class FitCheck(BaseModel):
    main_task: str = Field(
        default="", description="German, up to 12 words: main work of the job, or main business of the organisation in the text, never of the user."
    )
    reason: str = Field(
        description="German, 8 to 25 words, about the organisation or job itself and what matters for the user, "
        "e.g. 'Kanzlei in Bonn mit Schwerpunkt Mietrecht, berät auch abends.' Never start with 'Der Text' or 'Die Website'."
    )
    match: Match = Field(description="How well main_task fits what the user looks for.")
    checks: list[Check] = Field(default_factory=list, json_schema_extra={"maxItems": 8}, description="One entry per numbered criterion.")


class Fit(BaseModel):
    """Verified result, stored and shown to the user."""

    value: float
    rejected: bool = False
    reason: str = ""
    criteria: list[dict] = Field(default_factory=list)  # {text, verdict, evidence}
    wishes: float = 0.0  # share of the wishes found on the page
    nice: list[dict] = Field(default_factory=list)  # wishes in the user's own words that are met, like criteria
    bonus: float = 0.0  # what they add to the score. Nobody loses anything if nobody has it


SYSTEM = """You check strictly whether an organisation or job posting fits what the user looks for.
Go through every numbered criterion:
- "yes" only if the text proves it. "no" only if the text contradicts it. Otherwise "unknown".
- evidence: copy the proving words exactly from the text. Without a quote the verdict is "unknown".
- A criterion about something missing (e.g. "ohne Online-Buchung") is "no" if the text shows that thing.
match: compare main_task with what the user looks for.
- "exact": the main task or line of business is what the user looks for.
- "related": same field, but the main task differs, or the wanted topic is only a part of it.
- "different": another field, even if the employment type, place or single words fit.
{role}
Base everything only on the text, never on what you know about the name."""


ROLE = {
    "job_application": "The user is an applicant. The text is a job posting or the employer's website. main_task is the main work of the job.",
    "initiative": """The user wants to work for this business, which has not advertised a job. main_task is the business's own trade.
match: "exact" if somebody with the user's profession would work there, "related" if it is a neighbouring trade.""",
    "sales": """The user is a SELLER. The text is the website of a possible CUSTOMER, which will not mention the user's product.
main_task is the customer's own business (e.g. "italienisches Restaurant"), never the user's product.
match: "exact" if the customer's business is one of the target industries, "related" if it is close to them, else "different".""",
    "inquiry": """The user needs something. The text is the website of an organisation that might provide it.
main_task is that organisation's own business. match: "exact" if it can provide what the user needs.""",
}


def norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9+#]+", fold(text)))


_GENERIC = {"essen", "speisen", "gerichte", "kueche", "optionen", "angebot", "auswahl", "moeglich", "vorhanden", "verfuegbar"}


def _one_word(criterion: str) -> str:
    """'veganes Essen' stands or falls with 'vegan'."""
    words = criterion.split(":")[-1].split()
    telling = [w for w in words if fold(w) not in _GENERIC]
    if len(words) == 2 and len(telling) == 1:
        return re.sub(r"(?<=\w{4})e[srnm]?$", "", telling[0])
    return " ".join(words)


FILLER = {"kein", "keine", "keinen", "keiner", "ohne", "nicht", "eigene", "eigenes", "eigener", "online", "vorhanden", "haben", "noch"}


_SMALL = set(
    "fuer mit und oder der die das den dem des ein eine einen in im am an auf aus bei von vom zu zum zur bis ab als the for and with or of".split()
)


def stems_of(criterion: str) -> list[str]:
    """Patterns for all words that matter: the beginning of long ones, the whole of short ones. 'Hot Yoga' is more than 'Yoga'."""
    words = [w for w in norm(criterion).split() if w not in FILLER and w not in _SMALL and (len(w) > 1 or w.isdigit())]
    # of a long word three quarters: "Wimpernverlaengerung" is more than "Wimpern"
    return [rf"\b{re.escape(w[: max(7, len(w) * 3 // 4)])}" if len(w) > 3 else rf"\b{re.escape(w)}\b" for w in words]


def is_absence(criterion: str) -> bool:
    return bool(re.match(r"(kein|keine|keinen|keiner|ohne|noch kein\w*|nicht)\b", norm(criterion)))


_PEOPLE = r"(?:personen|gaeste\w*|plaetze\w*|sitzplaetze\w*|leute)"


def _capacity(criterion: str, body: str) -> dict | None:
    """'Platz für mindestens 40 Personen' is arithmetic, which a small model gets wrong ('Gruppen ab 10' passed as 40)."""
    low = fold(criterion)
    need = re.search(rf"(\d+)\s*{_PEOPLE}", low)
    if not need or re.search(r"maximal|hoechstens|bis zu|weniger", low):
        return None
    best, quote = 0, ""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", body):
        for m in re.finditer(rf"(?<!\d)(\d{{1,4}})\s*{_PEOPLE}", fold(sentence)):
            before = fold(sentence)[: m.start()].rstrip()
            if not re.search(r"\b(ab|mindestens|von)$", before) and int(m.group(1)) > best:  # "ab 10 Personen" is no capacity
                best, quote = int(m.group(1)), sentence.strip()[:200]
    if not best:
        return {"verdict": "unknown", "evidence": ""}
    return {"verdict": "yes" if best >= int(need.group(1)) else "no", "evidence": quote}


def _online_quote(criterion: str, body: str) -> str:
    """For 'keine Online-X': a line that offers X online. Looked up directly, a small model overlooks it too often."""
    stems = [w[:7] for w in norm(criterion).split() if len(w) > 5 and w not in FILLER]
    if "online" not in norm(criterion) or not stems:
        return ""
    for line in body.splitlines():
        for part in re.split(r"(?<=[.!?])\s+", line):
            low = fold(part)
            if "online" in low and any(s in low for s in stems) and not re.search(r"\b(kein\w*|nicht|nur telefonisch)\b", low):
                return part.strip()[:200]
    return ""


def _mentions(criterion: str, quote: str) -> bool:
    """For one-word criteria only ('Nur Vollzeit' does contradict 'Teilzeit möglich'). The quote must
    talk about the criterion itself: asking for Java does not prove that Python is unwanted, nor does 'KI' prove Python."""
    if len(norm(criterion.split(":")[-1]).split()) > 1 and not is_absence(criterion):
        return True
    if "online" in norm(criterion) and "online" not in quote:
        return False  # a phone reservation is no online booking
    words = [w[:6] for w in norm(criterion.split(":")[-1]).split() if (len(w) > 3 or w.isdigit()) and w not in FILLER] or norm(criterion).split()
    return any(w in quote for w in words)


_AGENCY_NAME = re.compile(r"personal(dienst|service|ueberlass|leas|manage|vermitt|partner|losung|loesung)|zeitarbeit|leiharbeit")
_AGENCY_TEXT = re.compile(
    r"[^.!?\n]*(?<!keine )(?<!ohne )\b"
    r"(Arbeitnehmerüberlassung|Zeitarbeit\w*|Leiharbeit\w*|(?:als|sind|ein\w*) (?:\w+ )?Personaldienstleist\w*)\b[^.!?\n]*",
    re.I,
)


def _agency(profile: TargetProfile, body: str) -> dict | None:
    """'Keine Zeitarbeit': agencies seldom say so in the title, but nearly always in the text."""
    wish = next((x for x in profile.exclusions if AGENCY_WISH.search(fold(x))), "")
    found = _AGENCY_TEXT.search(body) if wish else None
    return {"text": f"Keine {wish}", "verdict": "no", "evidence": found.group(0).strip(" *-•")[:200]} if found else None


def is_excluded(profile: TargetProfile, cand: Candidate) -> str:
    """Exclusion words count in the name and title only: 'kein Vertrieb' in a long text must not rule a job out."""
    head = f" {norm(cand.name + ' ' + (cand.title or ''))} "
    words = [(x, norm(x)) for x in profile.exclusions if norm(x)]
    # long words also count inside a compound: "Vertrieb" rules out "Innenvertrieb"
    agency = next((x for x in profile.exclusions if AGENCY_WISH.search(fold(x))), "")
    if agency and _AGENCY_NAME.search(fold(cand.name)):
        return agency
    calling = (cand.raw.get("occasion") or {}).get("kind") == "call"  # public bodies are exactly the ones who ask for offers
    public = next((x for x in profile.exclusions if PUBLIC_WISH.search(fold(x))), "")
    if (public or profile.small_only) and not calling and is_public_body(cand.name):
        return public or "öffentliche Einrichtung"
    if profile.small_only and is_corporation(cand.name):
        return "großer Konzern"
    return next((x for x, low in words if re.search(rf"\b{re.escape(low)}", head) or (len(low) >= 6 and low in head)), "")


_NO_ANSWER = re.compile(r"\b(unknown|unbekannt|exact|related|different|the|text states|no text|not mentioned|no|mentioned|n/a)\b", re.I)


_TEXT = (
    r"^(?:D(?:er|as) Text|Der Job|Die Stelle|Die Website|Die Webseite|Die Seite|Das Unternehmen|Die Ausschreibung|Die Beschreibung der Aufgaben|"
    r"Die (?:Stellen|Aufgaben)?(?:anzeige|beschreibung))"
)
_SAYS = r"(?:beschreibt|enthält|erwähnt|nennt|zeigt|handelt von)"
_CALLS_ITSELF = re.compile(rf"{_TEXT} (?:beschreibt|bezeichnet) (?:sich(?: selbst)?|(?:das|den|die) (?:\w+ ){0, 2}\w+) als (?=\S)", re.I)
_ABOUT = re.compile(rf"{_TEXT} {_SAYS} (?=(?:eine[mnr]?|ein|die|den|das|der|verschiedene)\b|[\"„'])", re.I)
_COPIED = re.compile(
    r":$|^(text|zitat|grund|begründung|job title|titel)\s*:|^(das sind )?(deine?|ihre?) (\w+ )?(aufgaben?|aufgabenbereich|rolle|fokus|profil)\b"
    r"|^unser|\b(uns|wir)\b|\b(der Organisation|des Textes|Hauptaufgabe)\b|\w=|^(die|der|das) \w+ und (ihre|seine) \w+\.?$",
    re.I,
)  # a piece of the posting, no reason


def _direct(reason: str) -> str:
    """'Der Text beschreibt einen Hof, der ...' becomes 'Ein Hof, der ...'."""
    reason = " ".join(re.sub(r"\s*\\?t?extbackslash", "", reason).split())
    short = _CALLS_ITSELF.sub("", reason)
    if short == reason:
        short = _ABOUT.sub("", reason)
    if short != reason:
        short = re.sub(r"^einen ", "Ein ", re.sub(r"^den ", "Der ", short, flags=re.I), flags=re.I)
    short = re.sub(r"^(?i:das|der|die|den) (?:[^\s,.]+ ){1,4}als (?=(?:einen?|mexikan|italien|griech|\w+isches) )", "", short)
    short = re.sub(r"^einen ", "Ein ", short)
    words = short.split()
    short = " ".join(words[:35]) + (" …" if len(words) > 35 else "")
    return short[:1].upper() + short[1:]


def _sentence(raw: FitCheck, own: str = "", name: str = "") -> str:
    """Small models sometimes answer with a single word, in English or by repeating the user; the main task then says more.
    A sentence that only repeats the name of the organisation is left out too."""
    said, called = set(norm(own).split()), set(norm(name).split())

    def empty(text: str) -> bool:
        words = set(norm(text).split())
        return len(words & said) > 0.7 * len(words) or words <= called or bool(_NO_ANSWER.search(text) or _COPIED.search(text))

    reason, task = _direct(raw.reason.strip()), raw.main_task.strip()
    if len(reason.split()) >= 5 and not empty(reason):
        return html.unescape(reason)
    return f"Schwerpunkt: {html.unescape(task)}" if len(task) >= 4 and not empty(task) else ""


_TASKS = re.compile(
    r"aufgabe|taetigkeit|beitrag|erwarte[nt] dich|dich\b.{0,12}erwartet|was du (machst|tust|bewegst)|"
    r"job ?beschreibung|responsibilit|your role|deine rolle"
)
_OTHER_PART = re.compile(r"profil|skillset|qualifikation|mitbring|bringst|anforderung|bieten|benefits|vorteile|kontakt|bewerb|ueber uns|zaehlt")
_DOING = re.compile(
    r"^(?!(?:\w*bildung|erfahrung|verguetung|bezahlung|bewerbung|vorstellung)\b)"
    r"(\w{4,}ung|mitarbeit|mithilfe|monitoring|pflege|analyse|betreuung|aufbau|recherche)\b (?!in deutsch)"
)  # a task without a heading
_CUT_OFF = re.compile(r"\b(z\. ?b|u\. ?a|inkl|bzw|ggf|ca|etc)\.?$|:$", re.I)


def _lines(text: str) -> list[str]:
    """Plain lines of a posting: without markdown, links and bullets."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", html.unescape(text))
    text = re.sub(r"[*#_`]+", "", text.replace("\\*", "∗")).replace("∗", "*")
    lines = (re.sub(r"\s+", " ", x).strip(" -•·–\t").lstrip("* ") for x in text.splitlines())
    return [x for x in lines if x]


def _is_heading(line: str) -> bool:
    return len(line.split()) <= 6 and line[-1] not in ".!?,;"


def quoted_task(text: str, wanted: str) -> str:
    """What the job is about in the words of the posting: the task that has most to do with the user's wish.
    Used when the model gave no usable reason, so that nobody has to open ten postings to compare them."""
    tasks, inside = [], False
    for line in _lines(text):
        if _is_heading(line):
            inside = bool(_TASKS.search(fold(line)))
        elif line.endswith(":"):  # "Diese Aufgaben erwarten dich, je nach Schwerpunkt:"
            inside = inside or bool(_TASKS.search(fold(line)))
        elif inside and not _OTHER_PART.search(fold(line)[:25]):
            tasks += [re.sub(r"^[^:.]{3,60}: ", "", s).strip() for s in re.split(r"(?<=[.!?])\s+", line)]
    tasks = tasks or [x for x in _lines(text) if _DOING.search(fold(x))]
    tasks = [s for s in tasks if 4 <= len(s.split()) <= 28 and not _CUT_OFF.search(s) and s.count("(") == s.count(")")]
    if not tasks:
        return ""
    want = {w[:6] for w in norm(wanted).split() if len(w) > 3 or w in {"ki", "it", "bim", "sql", "sap"}}
    best = max(tasks, key=lambda s: len(want & {w[:6] for w in norm(s).split()}))  # the first one wins a tie
    return f"Aus der Ausschreibung: „{best.rstrip(' .,;')}“"


_NOT_TELLING = re.compile(  # the end: pieces cut out of a longer sentence
    r"cookie|datenschutz|impressum|rights reserved|rechte vorbehalten|©|klick|browser|newsletter|copyright|javascript|agb|urheber|haftung"
    r"|vereinnahm|vereinbar|kopien|gebrauch ge|@|http|^(?-i:[a-zäöü])|-\w{0,2}[.!]?$",
    re.I,
)
_EMPTY_WORDS = {"suchen", "moecht", "wollen", "bieten", "brauch", "kleine", "unsere", "unsern", "meinen", "nachha", "durch"}
_EMPTY_WORDS |= {"platz", "person", "essen", "gaeste", "mindes", "beratu", "gruppe"}  # stand on nearly every website


def quoted_site(text: str, goal: str, wishes: str, known: str) -> str:
    """The sentence on the website that has most to do with the user's goal: one of the wishes, or at least two words of the goal.
    known: kind and place, which every match shares."""

    def stems(x: str) -> set[str]:
        return {w[:6] for w in norm(x).split() if len(w) > 4} - {w[:6] for w in norm(known).split()} - _EMPTY_WORDS

    want, strong = stems(f"{goal} {wishes}"), stems(wishes)
    best, most = "", 0
    for line in _lines(text):
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            words = {w[:6] for w in norm(sentence).split()}
            score = len(words & want) + len(words & strong)
            if score > max(most, 1) and 5 <= len(sentence.split()) <= 25 and sentence[-1] in ".!" and not _NOT_TELLING.search(sentence):
                best, most = sentence, score
    return f"Auf der Website: „{best.rstrip(' .')}“" if best else ""


def weight_of(occasion: dict) -> float:
    """How much a public occasion lifts a match: a fresh, large contract nearby fully, an old and small one hardly."""
    return 0.7 + 0.3 * occasion["strength"]


def quoted_notice(about: str, title: str, wanted: str) -> str:
    """The sentence of a public notice that has most to do with the user's trade, unless it only repeats the title."""
    want, known = {w[:6] for w in norm(wanted).split() if len(w) > 4}, set(norm(title).split())
    parts = [s.strip() for s in SENTENCE.split(about) if 5 <= len(s.split()) <= 32 and not _NOT_TELLING.search(s)]
    parts = [s for s in parts if len(set(norm(s).split()) - known) >= 4]
    if not parts:
        return ""
    best = max(parts, key=lambda s: len(want & {w[:6] for w in norm(s).split()}))
    return f"Aus der Bekanntmachung: „{best.rstrip(' .')}“"


def by_code(criterion: str, body: str) -> dict | None:
    """Criteria that need no model: capacities, single words and things offered online."""
    if " oder " in criterion:
        ways = [by_code(x, body) for x in criterion.split(" oder ")]
        met = next((w for w in ways if w and w["verdict"] == "yes"), None)
        return met or (ways[0] if all(w and w["verdict"] == "no" for w in ways) else None)
    seats = _capacity(criterion, body)
    if seats:
        return seats
    word = criterion.split(":")[-1].strip()
    if len(word.split()) == 1:
        if denied := re.search(rf"\b(?:kein|keine|keinen|ohne)\s+{re.escape(word)}\b", body, re.I):  # with the sentence around it
            start = max(body.rfind(c, 0, denied.start()) for c in ".!?\n") + 1
            return {"verdict": "no", "evidence": re.match(r"[^.!?\n]*", body[start:])[0].strip()[:200]}
    direct = "" if is_absence(criterion) or len(word.split()) > 4 else told(_one_word(criterion), body) or told(word, body)
    if direct:
        return {"verdict": "yes", "evidence": direct}
    if not is_absence(criterion) and len(word.split()) < 3 and (no := forbidden(word, body)):
        return {"verdict": "no", "evidence": no}
    contrary = _online_quote(criterion, body) if is_absence(criterion) else ""
    return {"verdict": "no", "evidence": contrary} if contrary else None


_OF_WORK = re.compile(r"ohne \w*(?:nacht|schicht|wochenend|bereitschaft|rufbereit|reisetaetig|ueberstunden|akkord)")


def _without_it(criterion: str, body: str) -> dict | None:
    """'Ohne Nachtdienst': a posting that offers extra pay for night shifts says no, 'kein Nachtdienst' says yes, and most say nothing."""
    if not _OF_WORK.match(fold(criterion)):
        return None
    thing = criterion.split(" ", 1)[1]
    if there := told(thing, body):
        return {"verdict": "no", "evidence": there}
    free = re.search(rf"[^.!?\n]*\b(?:kein\w*|ohne)\s+(?:\w+\s+){{0,2}}{re.escape(fold(thing)[:7])}[^.!?\n]*", fold(body))
    return {"verdict": "yes", "evidence": body[free.start() : free.end()].strip()[:200]} if free and len(fold(body)) == len(body) else None


def map_proof(profile: TargetProfile, cand: Candidate) -> int:
    """How many needs the map proves already, less those it denies: such a place is read first, however far away the others are."""
    return proofs(profile.must_have, cand.name, cand.raw)


def proofs(needs: list[str], name: str, raw: dict) -> int:
    said = " ".join(str(raw.get(k) or "") for k in ("description", "operator", "brand", "speciality", "note", "alt_name", "official_name"))
    total = 0
    for need in needs:
        if is_absence(need):
            continue
        if when := open_then(need, raw):
            total += 1 if when["verdict"] == "yes" else -1
        elif on_map(need, raw) or (not re.search(r"\d", need) and told(need, f"{name}\n{said}")):
            total += 1
        elif denied(need, raw):
            total -= 1
    return total


@lru_cache(maxsize=500)
def _is_a_name(criterion: str) -> bool:
    """'Handwerkskammer' and 'Rotes Kreuz': every guild and every sponsor mentions them, but only their own name makes them one."""
    from reachpilot.named import kinds_in

    return any(kind in ("Kammer", "Hilfsorganisation") for kind, _, _ in kinds_in(fold(criterion)))


_ITS_MEMBERS = re.compile(r"\be\. ?v\b|\bunser\w* verein\b|\bvereins(?:mitglied|heim|leben|gelaende|satzung)")


def _is_no_club(criterion: str, body: str, raw: dict) -> bool:
    """'Laufverein' asks for a club: a gym with a treadmill is none."""
    if not raw.get("name") or not re.search(r"\w{3}verein$", fold(criterion)):
        return False
    return not ("club" in raw or CLUB.search(raw["name"]) or CLUB.search(str(raw.get("operator") or "")) or _ITS_MEMBERS.search(fold(body)))


def known_of(criterion: str, body: str, raw: dict) -> dict | None:
    """What the website says in so many words, or else what the map says."""
    if _is_no_club(criterion, body, raw):
        return None
    if raw.get("name") and _is_a_name(criterion):
        itself = "\n".join(str(raw[k]) for k in ("name", "official_name", "alt_name", "short_name", "operator", "brand") if raw.get(k))
        said = on_map(criterion, raw) or told(criterion, itself)
        return {"verdict": "yes", "evidence": said} if said else None
    if is_time(criterion):
        return open_then(criterion, raw, body)
    if work := _without_it(criterion, body):
        return work
    found = by_code(criterion, body)
    if found and found["verdict"] == "yes" or is_absence(criterion):
        return found
    if fact := on_map(criterion, raw):
        return {"verdict": "yes", "evidence": fact}
    no = denied(criterion, raw)
    return {"verdict": "no", "evidence": no} if no else found


ELSEWHERE = 60.0  # kilometres assumed for a job from home whose employer sits in another town


def way_to(cand: Candidate, profile: TargetProfile) -> float:
    """How far away it is from the place somebody named."""
    km = cand.distance_km if cand.distance_km is not None else (cand.raw.get("_place") or {}).get("km")
    if km is None and profile.regions and cand.city and not any(fold(r).split()[0] in fold(cand.city) for r in profile.regions):
        return ELSEWHERE if cand.raw.get("remote") or cand.title else 0.0
    return km or 0.0


def clearness(check: dict, name: str, body: str) -> float:
    """1 if the map or the name of the place says it, less for a word that stands on the page once."""
    if check["verdict"] != "yes" or not check["evidence"]:
        return 1.0
    if re.match(r"(?:Laut )?Karte: |Website: ", check["evidence"]) or norm(check["evidence"]) in norm(name) or told(check["text"], name):
        return 1.0
    return ONCE + (1 - ONCE) * min(how_often(check["text"].split(":")[-1], body) - 1, 4) / 4


def _digest(body: str, wishes: list[str], limit: int = 5000) -> str:
    """Reading is what costs a local model the most time: the beginning, plus every line about the user's criteria."""
    if len(body) <= limit:
        return body
    start = body[: limit // 2]
    stems = {w[:6] for x in wishes for w in norm(x).split() if len(w) > 4 and w not in FILLER}
    rest = [line for line in body[limit // 2 :].splitlines() if any(s in fold(line) for s in stems)]
    more = "\n".join(rest)[: limit // 2]
    return f"{start}\n[...]\n{more or body[limit // 2 : limit]}"


_SURE = 0.62  # similarity of a sentence to a criterion from which it is shown as "probably"


def _sentences(body: str) -> list[str]:
    parts = [s.strip() for line in _lines(body) for s in re.split(r"(?<=[.!?])\s+", line)]
    return [s for s in dict.fromkeys(parts) if 3 <= len(s.split()) <= 35 and not _NOT_TELLING.search(s)]


def judged_by_code(criteria: list[str], known: dict, body: str, matcher: Embedder | None) -> list[Check]:
    """For the quick search: a sentence with all words of the criterion proves it, a sentence with the same meaning makes it probable."""
    out, lines = [], _sentences(body)
    for i, criterion in enumerate(criteria, 1):
        if known[criterion] or is_absence(criterion) or not lines:
            continue
        thing = criterion.split(":")[-1]
        stems, words = stems_of(thing), [w for w in thing.split() if norm(w) and norm(w) not in _SMALL | FILLER]
        proof = ""
        if len(stems) > 1:  # of a single word the page has been asked already, and with more care
            near = (s for s in lines if all(re.search(x, n := norm(s)) and not is_negated(n, x) for x in stems))
            proof = next((s for s in near if all(told(w, s) for w in words)), "")
        if proof:
            out.append(Check(number=i, evidence=proof, verdict="yes"))
        elif matcher and len(stems) > 1:
            try:
                vectors = matcher.embed([f"task: search result | query: {criterion}", *(f"title: none | text: {s}" for s in lines[:80])])
            except Exception:
                continue
            close = vectors[1:] @ vectors[0]
            if close.max() >= _SURE:
                known[criterion] = {"verdict": "likely", "evidence": lines[int(close.argmax())][:200]}
    return out


def check_fit(profile: TargetProfile, cand: Candidate, text: str, llm: LLMProvider | None, matcher: Embedder | None = None) -> Fit:
    """llm None: the quick search, decided by code and the small model alone."""
    word = is_excluded(profile, cand)
    if word:
        return Fit(value=0.0, rejected=True, reason=f"Ausschluss: {word}")
    criteria = profile.criteria()
    noted = [v for k, v in cand.raw.items() if k in TAGS and isinstance(v, str) and v]
    tags = "\n".join(f"Laut Karte: {re.sub(r' *; *', ', ', v).replace('_', ' ')}" for v in noted)
    occasion = cand.raw.get("occasion") or {}
    said = f"{occasion['title']}\n{cand.raw.get('about', '')}\n" if occasion else ""  # from the open data
    body = f"{cand.title or ''}\n{cand.name}, {cand.city}\n{tags}\n{said}{text}"
    if profile.small_only and occasion.get("kind") != "call":
        staff, quote = staff_in(text)
        if staff > MOST_STAFF:
            size = {"text": f"Höchstens {MOST_STAFF:,} Mitarbeitende".replace(",", "."), "verdict": "no", "evidence": quote}
            return Fit(value=0.0, rejected=True, reason="Ausschluss: großer Konzern", criteria=[size])
    agency = _agency(profile, body) if profile.mode == "job_application" else None
    if agency:
        return Fit(value=0.0, rejected=True, reason=f"Ausschluss: {agency['text'][6:]}", criteria=[agency])
    known = {c: known_of(c, body, cand.raw) for c in criteria}
    for hours in cand.raw.get("hours") or []:  # stated by the employer in a field of the job board, not in the text
        if f"Anstellungsart: {hours}" in known:
            known[f"Anstellungsart: {hours}"] = {"verdict": "yes", "evidence": f"Arbeitszeit laut Jobbörse: {hours}"}
    failed = next((c for c, found in known.items() if found and found["verdict"] == "no"), None)
    if failed:  # decided without the model, which saves its slowest step
        result = [{"text": c} | (known[c] or {"verdict": "unknown", "evidence": ""}) for c in criteria]
        return Fit(value=0.1, rejected=True, reason=f"Nicht erfüllt: {failed}", criteria=result)
    # writing is what costs a local model time: it is asked only for what code has not found already
    listing = "\n".join(f"{i}. {c}" for i, c in enumerate(criteria, 1) if not known[c]) or "(none, leave checks empty)"
    if profile.mode == "job_application" and not profile.from_map:
        quote_known = quoted_task(text, " ".join([*profile.job_titles, *profile.keywords, *profile.must_have]))
    elif occasion.get("kind") == "call":
        quote_known = quoted_notice(cand.raw.get("about", ""), occasion["title"], " ".join([profile.offer_summary, *profile.must_have]))
    else:  # what the website says about the user's wishes tells more than "a law firm that offers legal advice"
        wish_words = " ".join([*profile.must_have, *profile.nice_to_have])
        quote_known = quoted_site(text, profile.offer_summary, wish_words, " ".join([*profile.industries, *profile.regions, cand.name]))
    no_reason = '\n\nThe reason is known already: answer reason with "".' if quote_known else ""
    wishes = ", ".join(profile.nice_to_have) or "-"
    user = (
        f"The user looks for: {profile.offer_summary}\nJob titles: {', '.join(profile.job_titles) or '-'}\n"
        f"Industries: {', '.join(profile.industries) or '-'}\nWishes: {wishes}\nFurther details: {profile.details or '-'}\n\n"
        f"Criteria:\n{listing}\n\nText:\n{_digest(body, [*criteria, *profile.nice_to_have])}{no_reason}"
    )
    role = ROLE["initiative"] if profile.from_map else ROLE[profile.mode]
    if llm:
        raw = llm.complete(SYSTEM.replace("{role}", role), user, FitCheck)
    else:
        raw = FitCheck(reason="", match=cand.match or "exact", checks=judged_by_code(criteria, known, body, matcher))
    corpus = norm(body)
    by_number = {c.number: c for c in raw.checks}
    result = []
    for i, text_ in enumerate(criteria, 1):
        if known[text_]:
            result.append({"text": text_} | known[text_])
            continue
        c = by_number.get(i)
        quote = norm(c.evidence) if c else ""
        proven = c is not None and c.verdict != "unknown" and len(quote) >= MIN_QUOTE and quote in corpus and _mentions(text_, quote)
        if not proven and is_absence(text_):  # nobody writes "we have no online booking": finding nothing is the best evidence there is
            result.append({"text": text_, "verdict": "likely", "evidence": ""})
            continue
        result.append({"text": text_, "verdict": c.verdict if proven else "unknown", "evidence": c.evidence.strip() if proven else ""})
    relevance = RELEVANCE[raw.match]
    if cand.match:  # second opinion: titles sorted side by side, or the category on the map, which is hardly ever wrong
        trust = 1.0 if occasion else 0.8 if cand.source == "openstreetmap" else 0.5  # a public occasion is a fact, not an opinion
        relevance = trust * RELEVANCE[cand.match] + (1 - trust) * relevance
    advert = profile.mode == "job_application" and not profile.from_map
    if result:
        clear = {r["text"]: 1.0 if advert or on_map(r["text"], cand.raw) else clearness(r, cand.name, body) for r in result if r["verdict"] == "yes"}
        share = sum({"likely": 0.7, "unknown": UNKNOWN_SHARE, "no": 0.0}.get(r["verdict"], clear.get(r["text"], 1.0)) for r in result) / len(result)
        value = 0.6 * relevance + 0.4 * share
        if relevance < 0.4:  # criteria cannot rescue a different profession or industry
            value = min(value, 0.3)
    else:
        value = relevance
    rejected = any(r["verdict"] == "no" for r in result)
    anybody = bool(profile.industries) and set(profile.industries) <= ANYBODY
    if anybody and result and not rejected and not any(r["verdict"] in ("yes", "likely") for r in result):
        lacking = ", ".join(r["text"] for r in result)  # "persische Lebensmittel" in just any shop: without a proof it is the locksmith next door
        return Fit(value=0.1, rejected=True, reason=f"Nicht belegt: {lacking}", criteria=result)
    wanted = " ".join([profile.offer_summary, *profile.job_titles])
    seen = " ".join([cand.name, cand.title or "", cand.city, *profile.regions, *profile.industries, "das die ein in"])
    if (thing := cand.raw.get("_instead")) and not rejected:  # another kind of place was asked, because there are few of the right one
        if not any(norm(thing) in norm(r["text"]) and r["verdict"] in ("yes", "likely") for r in result):
            return Fit(value=0.1, rejected=True, reason=f"Nicht belegt: {thing}", criteria=result)
        value *= INSTEAD
    share_of_wishes = 0.0
    said = quote_known or _sentence(raw, wanted, seen)
    if occasion and norm(occasion["title"]) in norm(said):  # it stands above already
        said = ""
    own, nice = profile.own_wishes(), []
    if own and not rejected:  # "am liebsten vegane Küche": whoever has it comes first, but nobody is left out
        found = {profile.exactly(w): known_of(profile.exactly(w), body, cand.raw) or {} for w in own}
        nice = [{"text": w} | f for w, f in found.items() if f.get("verdict") == "yes"]
    if not advert:
        usual = [w for w in profile.nice_to_have if w not in own]
        if usual and not rejected:  # wishes decide between matches that are otherwise equal
            met = sum((known_of(w, body, cand.raw) or {}).get("verdict") == "yes" for w in usual)
            value *= 1 - USUAL_WISH * (1 - min(met / min(len(usual), 2), 1.0))
            share_of_wishes = (met + len(nice)) / len(profile.nice_to_have)
        if occasion:  # nearness is part of its strength
            value *= weight_of(occasion)
        if not text and not occasion and not (cand.website or cand.phone or cand.email):
            value *= 0.95  # the right kind of place, but nobody can ask there
    if not occasion and (km := way_to(cand, profile)):  # somebody who names a town wants the nearest of all that fit
        value *= 1 - WAY * km / (km + max(profile.radius_km, 1))
    return Fit(
        value=min(value, 0.25) if rejected else value,
        rejected=rejected,
        reason=said,
        criteria=result,
        wishes=round(share_of_wishes, 2),
        nice=nice,
        bonus=round(OWN_WISH * len(nice) / len(own), 3) if own else 0.0,
    )
