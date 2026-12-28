"""Several providers have answered: what do they cost, when could it be, and what do they still want to know?

Every amount is copied from the reply. ReachPilot multiplies prices per person by the size of the group and shows how it did that. Where a
reply names several fixed amounts, it adds nothing up: they may be alternatives."""

import re
from datetime import date

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from reachpilot.embed import fold
from reachpilot.models import Entry, Organisation, Track
from reachpilot.replies import _MONEY, _SENTENCE, find_dates, kind_of, own_words, spoken

_PER = (  # what stands right after or right before an amount
    ("person", r"pro person|p\. ?p\.|pro kopf|pro gast|je person|je gast|/ ?person|pro kind|je kind"),
    ("hour", r"pro stunde|die stunde|je stunde|/ ?std|/ ?h\b|stundensatz"),
    ("month", r"pro monat|im monat|monatlich|/ ?monat"),
    ("metre", r"pro (?:qm|m2|m²|quadratmeter|meter)|/ ?(?:qm|m²|m)\b"),
)
_NO_PRICE = re.compile(r"kaution|anzahlung|stornier|pfand|rabatt|nachlass|\bab einem (?:wert|umsatz)|mindestumsatz")
PER_WORDS = {"person": "pro Person", "hour": "pro Stunde", "month": "pro Monat", "metre": "pro Meter", "": ""}


class Amount(BaseModel):
    value: float
    words: str  # as written
    per: str = ""  # person | hour | month | metre | "" for a fixed price
    counts: bool = True  # deposits and discounts are shown, but never added


class Quote(BaseModel):
    org: int
    name: str
    city: str = ""
    state: str = "open"
    kind: str = ""
    amounts: list[Amount] = Field(default_factory=list)
    total: float | None = None  # for the whole group, only if that is certain
    how: str = ""  # "40 × 34,50 € + 180 €"
    dates: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    said: str = ""


def euros(value: float) -> str:
    text = f"{value:,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")
    return f"{text.removesuffix(',00')} €"


def _value(words: str) -> float:
    number = re.sub(r"[^\d.,]", "", words)
    return float(number.replace(".", "").replace(",", ".") if "," in number or re.search(r"\.\d{3}\b", number) else number)


def amounts_in(text: str) -> list[Amount]:
    out: list[Amount] = []
    for sentence in _SENTENCE.split(re.sub(r"\bp\. ?P\.", "pro Person", text)):  # these full stops end no sentence
        found = list(_MONEY.finditer(sentence))
        for i, m in enumerate(found):
            after = fold(sentence[m.end() : found[i + 1].start() if i + 1 < len(found) else None])[:28]
            part = fold(sentence[found[i - 1].end() if i else 0 : m.end()]) + after
            per = next((k for k, words in _PER if re.search(rf"^\W{{0,3}}(?:inkl\.? )?(?:{words})", after)), "")
            per = per or next((k for k, words in _PER if re.search(words, fold(sentence[max(0, m.start() - 24) : m.start()]))), "")
            out.append(Amount(value=_value(m[0]), words=m[0].strip(), per=per, counts=not _NO_PRICE.search(part)))
    return out


def total_of(amounts: list[Amount], people: int) -> tuple[float | None, str]:
    """(1560.0, '40 × 34,50 € + 180 €') or (None, '') when adding would be guessing."""
    real = [a for a in amounts if a.counts]
    fixed, each = [a for a in real if not a.per], [a for a in real if a.per == "person"]
    if len(fixed) > 1 or len(each) > 1 or any(a.per in ("hour", "month", "metre") for a in real) or not real or (each and not people):
        return None, ""
    parts = [f"{people} × {euros(a.value)}" for a in each] + [euros(a.value) for a in fixed]
    return sum(a.value * people for a in each) + sum(a.value for a in fixed), " + ".join(parts) if each else ""


def group_size(text: str) -> int:
    m = re.search(r"\b(\d{1,4})\s+(?:gaest|person|leute|kinder|teilnehm|mann\b)", fold(text))
    return int(m[1]) if m else 0


def quotes_for(session: Session, campaign_id: int, people: int, today: date | None = None) -> list[Quote]:
    """Everybody whose reply was pasted, the cheapest first, then the others, those who declined last."""
    rows = session.exec(
        select(Entry, Organisation)
        .join(Organisation, Organisation.id == Entry.organisation_id)
        .where(Organisation.campaign_id == campaign_id, Entry.kind == "reply")
        .order_by(Entry.id)
    ).all()
    states = dict(session.exec(select(Track.organisation_id, Track.state)).all())
    texts: dict[int, tuple[Organisation, list[str]]] = {}
    for entry, org in rows:
        texts.setdefault(org.id, (org, []))[1].append(own_words(entry.text))
    out = []
    for org, parts in texts.values():
        latest = parts[-1]
        amounts = next((a for a in (amounts_in(x) for x in reversed(parts)) if a), [])  # the newest reply that names a price
        dates = find_dates(latest, today or date.today())
        total, how = total_of(amounts, people)
        questions = [s.strip() for s in _SENTENCE.split(latest) if s.strip().endswith("?")][:3]
        state = states.get(org.id, "open")
        kind = "decline" if state == "lost" else kind_of(latest, dates, [a.words for a in amounts])[0]
        out.append(
            Quote(org=org.id, name=org.name, city=org.city, state=state, kind=kind, amounts=amounts, total=total, how=how).model_copy(
                update={"dates": [spoken(d) for d, _ in dates[:3]], "questions": questions, "said": latest[:600]}
            )
        )
    return sorted(out, key=lambda q: (q.kind == "decline", q.total is None, q.total or 0, q.name))
