"""Checks one organisation against the user's criteria. Every yes/no needs a quote that really is in the text."""

import html
import re
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMProvider
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

MIN_QUOTE = 4
TAGS = ("cuisine", "description", "operator", "brand")  # OpenStreetMap facts worth reading
UNKNOWN_SHARE = 0.35  # an unproven criterion counts a little, a proven one fully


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


def _keyword_quote(criterion: str, body: str) -> str:
    """A one-word criterion such as 'Python' is looked up directly; returns the words around it."""
    word = criterion.split(":")[-1].strip()
    if len(word.split()) != 1 or len(word) < 2:
        return ""
    m = re.search(rf"(?<!\w)(?<!kein )(?<!keine ){re.escape(word)}(?!\w)", body, re.I)
    if not m:
        return ""
    line_start, line_end = body.rfind("\n", 0, m.start()) + 1, body.find("\n", m.end())
    line_end = len(body) if line_end < 0 else line_end
    return body[max(line_start, m.start() - 60) : min(line_end, m.end() + 60)].strip()


FILLER = {"kein", "keine", "keinen", "keiner", "ohne", "nicht", "eigene", "eigenes", "eigener", "online", "vorhanden", "haben", "noch"}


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


def is_excluded(profile: TargetProfile, cand: Candidate) -> str:
    """Exclusion words count in the name and title only: 'kein Vertrieb' in a long text must not rule a job out."""
    head = f" {norm(cand.name + ' ' + (cand.title or ''))} "
    words = [(x, norm(x)) for x in profile.exclusions if norm(x)]
    # long words also count inside a compound: "Vertrieb" rules out "Innenvertrieb"
    return next((x for x, low in words if re.search(rf"\b{re.escape(low)}", head) or (len(low) >= 6 and low in head)), "")


_NO_ANSWER = re.compile(r"\b(unknown|unbekannt|exact|related|different|the|text states|no text|not mentioned|n/a)\b", re.I)


_TEXT = r"^(?:Der Text|Die Website|Die Webseite|Die Seite|Das Unternehmen|Die Stellenanzeige)"
_CALLS_ITSELF = re.compile(rf"{_TEXT} (?:beschreibt|bezeichnet) (?:sich(?: selbst)?|(?:das|den|die) \w+) als (?=\S)", re.I)
_ABOUT = re.compile(rf"{_TEXT} (?:beschreibt|enthält|zeigt|handelt von) (?=(?:eine[mnr]?|ein|die|den|das|der)\b)", re.I)


def _direct(reason: str) -> str:
    """'Der Text beschreibt einen Hof, der ...' becomes 'Ein Hof, der ...'."""
    short = _CALLS_ITSELF.sub("", reason)
    if short == reason:
        short = _ABOUT.sub("", reason)
        if short != reason:
            short = re.sub(r"^einen ", "Ein ", re.sub(r"^den ", "Der ", short, flags=re.I), flags=re.I)
    return short[:1].upper() + short[1:]


def _sentence(raw: FitCheck, own: str = "", name: str = "") -> str:
    """Small models sometimes answer with a single word, in English or by repeating the user; the main task then says more.
    A sentence that only repeats the name of the organisation is left out too."""
    said, called = set(norm(own).split()), set(norm(name).split())

    def empty(text: str) -> bool:
        words = set(norm(text).split())
        return len(words & said) > 0.7 * len(words) or words <= called or bool(_NO_ANSWER.search(text))

    reason, task = _direct(raw.reason.strip()), raw.main_task.strip()
    if len(reason.split()) >= 5 and not empty(reason):
        return html.unescape(reason)
    return f"Schwerpunkt: {html.unescape(task)}" if len(task) >= 4 and not empty(task) else ""


def by_code(criterion: str, body: str) -> dict | None:
    """Criteria that need no model: capacities, single words and things offered online."""
    seats = _capacity(criterion, body)
    if seats:
        return seats
    word = criterion.split(":")[-1].strip()
    if len(word.split()) == 1:
        denied = re.search(rf"[^.!?\n]*\b(?:kein|keine|keinen|ohne)\s+{re.escape(word)}\b[^.!?\n]*", body, re.I)
        if denied:
            return {"verdict": "no", "evidence": denied.group(0).strip()[:200]}
    direct = _keyword_quote(criterion, body)
    if direct:
        return {"verdict": "yes", "evidence": direct}
    contrary = _online_quote(criterion, body) if is_absence(criterion) else ""
    return {"verdict": "no", "evidence": contrary} if contrary else None


def _digest(body: str, wishes: list[str], limit: int = 5000) -> str:
    """Reading is what costs a local model the most time: the beginning, plus every line about the user's criteria."""
    if len(body) <= limit:
        return body
    start = body[: limit // 2]
    stems = {w[:6] for x in wishes for w in norm(x).split() if len(w) > 4 and w not in FILLER}
    rest = [line for line in body[limit // 2 :].splitlines() if any(s in fold(line) for s in stems)]
    more = "\n".join(rest)[: limit // 2]
    return f"{start}\n[...]\n{more or body[limit // 2 : limit]}"


def check_fit(profile: TargetProfile, cand: Candidate, text: str, llm: LLMProvider) -> Fit:
    word = is_excluded(profile, cand)
    if word:
        return Fit(value=0.0, rejected=True, reason=f"Ausschluss: {word}")
    criteria = profile.criteria()
    tags = "; ".join(f"{k}={v}" for k, v in cand.raw.items() if k in TAGS and isinstance(v, str) and v)
    body = f"{cand.title or ''}\n{cand.name}, {cand.city}\n{tags}\n{text}"
    known = {c: by_code(c, body) for c in criteria}
    failed = next((c for c, found in known.items() if found and found["verdict"] == "no"), None)
    if failed:  # decided without the model, which saves its slowest step
        result = [{"text": c} | (known[c] or {"verdict": "unknown", "evidence": ""}) for c in criteria]
        return Fit(value=0.1, rejected=True, reason=f"Nicht erfüllt: {failed}", criteria=result)
    listing = "\n".join(f"{i}. {c}" for i, c in enumerate(criteria, 1)) or "(none)"
    wishes = ", ".join(profile.nice_to_have) or "-"
    user = (
        f"The user looks for: {profile.offer_summary}\nJob titles: {', '.join(profile.job_titles) or '-'}\n"
        f"Industries: {', '.join(profile.industries) or '-'}\nWishes: {wishes}\nFurther details: {profile.details or '-'}\n\n"
        f"Criteria:\n{listing}\n\nText:\n{_digest(body, [*criteria, *profile.nice_to_have])}"
    )
    role = ROLE["initiative"] if profile.from_map else ROLE[profile.mode]
    raw = llm.complete(SYSTEM.replace("{role}", role), user, FitCheck)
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
        trust = 0.8 if cand.source == "openstreetmap" else 0.5
        relevance = trust * RELEVANCE[cand.match] + (1 - trust) * relevance
    if result:
        share = sum({"yes": 1.0, "likely": 0.7, "unknown": UNKNOWN_SHARE, "no": 0.0}[r["verdict"]] for r in result) / len(result)
        value = 0.6 * relevance + 0.4 * share
        if relevance < 0.4:  # criteria cannot rescue a different profession or industry
            value = min(value, 0.3)
    else:
        value = relevance
    rejected = any(r["verdict"] == "no" for r in result)
    return Fit(
        value=min(value, 0.25) if rejected else value, rejected=rejected, reason=_sentence(raw, profile.offer_summary, cand.name), criteria=result
    )
