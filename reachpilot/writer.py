"""Writes one personal message per organisation, grounded in the user's documents and the research."""

import re

from pydantic import BaseModel, Field

from reachpilot.agent.research import OrgFacts
from reachpilot.choices import notes_of
from reachpilot.concepts import get
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import Chunk
from reachpilot.occasions import headed, opener, spoken
from reachpilot.people import hello as greet
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate

GROUNDING_THRESHOLD = 0.6
_PLACEHOLDER = re.compile(r"\[[^\]\n]{2,40}\]")  # "[mein Unternehmen]" must never reach a recipient


class Match(BaseModel):
    """One wish of the organisation and the passage from the user's documents that answers it."""

    wanted: str
    proof: str


class Letter(BaseModel):
    subject: str
    body: str = Field(description="2 to 4 sentences, 40-90 words, without opening, greeting, question or sign-off.")
    claims_used: list[str] = Field(default_factory=list, description="Every statement about the sender, copied from the sender documents.")


class Draft(Letter):
    """The finished message. Only the body is written by the model; the short variants are put together in code."""

    call_script: str = ""
    form_text: str = ""
    linkedin_text: str = Field(default="", max_length=300)


SYSTEM = """You write the middle part of a short, personal message from the sender to one organisation, in {language}.
The opening about the organisation and the closing are added later, so write neither.
- 2 to 4 sentences in the first person. For each pair: say what the sender has done (from "Sender") and, only if it is
  obvious, how it helps with "They". Do not list skills one after another.
- Statements about the sender may ONLY come from the pairs (or, if there are none, from the sender documents); list each one
  in claims_used. What THEY want is never something the sender already does or knows.
- Never invent numbers, names, links, prices or experience. No placeholders in square brackets.
- Plain and concrete. No "beeindruckt", "begeistert", "überzeugt", "qualifiziert". No greeting, no sign-off, no questions.
- Mode job_application: what the sender brings along. Mode sales: what the product does for them. Mode inquiry: what the sender needs."""

_TOKEN = re.compile(r"[a-z0-9äöüß+#]{4,}")
_FIRST_PERSON = re.compile(r"\b(ich|mein\w*|mir|mich|wir|unser\w*|i|my|we|our)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])(?<!\b[A-ZÄÖÜ]\.)(?<!\b[A-ZÄÖÜ]{2}\.)(?<!\bz\. B\.)(?<!\bca\.)\s+|\n+")  # not after "ED." or "z. B."
_WORD = re.compile(r"[a-z0-9äöüß+#.]+")
# Words that state a capability or credential. In a sentence about the sender they must be backed by the documents.
CLAIM_TERMS = {
    "python",
    "java",
    "javascript",
    "typescript",
    "kotlin",
    "swift",
    "go",
    "rust",
    "c++",
    "c#",
    "php",
    "ruby",
    "scala",
    "sql",
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "spring",
    "django",
    "flask",
    "fastapi",
    "react",
    "angular",
    "vue",
    "flutter",
    "android",
    "ios",
    "docker",
    "kubernetes",
    "terraform",
    "aws",
    "azure",
    "gcp",
    "linux",
    "sap",
    "salesforce",
    "excel",
    "power",
    "tableau",
    "spark",
    "hadoop",
    "tensorflow",
    "pytorch",
    "llm",
    "ml",
    "scrum",
    "itil",
    "cisco",
    "bachelor",
    "master",
    "promotion",
    "doktor",
    "diplom",
    "zertifikat",
    "zertifiziert",
    "certified",
    "phd",
    "mba",
    "teamleiter",
    "teamleitung",
    "leiter",
    "head",
    "senior",
    "lead",
    "geschäftsführer",
    "gründer",
    "founder",
}


def unsupported_body_sentences(body: str, grounding: str) -> list[str]:
    """First-person sentences that name a skill, credential, role or number not found in the sender's documents."""
    pool = set(_WORD.findall(fold(grounding)))
    pool |= {w.strip(".") for w in pool}
    bad = []
    for sentence in _SENTENCE.split(body):
        if not _FIRST_PERSON.search(sentence):
            continue
        words = {w.strip(".") for w in _WORD.findall(fold(sentence))}
        claims = {w for w in words if w in CLAIM_TERMS or any(ch.isdigit() for ch in w)}
        if claims - pool:
            bad.append(sentence.strip())
    return bad


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(fold(text)))


def unsupported_claims(claims: list[str], grounding: str) -> list[str]:
    pool = _tokens(grounding)
    bad = []
    for claim in claims:
        if re.match(r"\s*(sie|ihr|ihre)\b", claim, re.I):  # about the organisation, not about the sender
            continue
        toks = _tokens(claim)
        if toks and len(toks & pool) / len(toks) < GROUNDING_THRESHOLD:
            bad.append(claim)
    return bad


_LINK = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|de|org|net|io)/\S+|[\w.+-]+@[\w-]+\.\w+|\+?\d[\d /()-]{7,}\d")
_FALSE_PAST = re.compile(  # things that never happened, and empty self-praise
    r"\b(beworben|telefoniert|besucht habe|wie besprochen|beeindruckt|begeistert|überzeugt|qualifiziert|erfahrener|motiviert\w*|flexibler)\b", re.I
)
_GREETING = re.compile(r"^\s*(sehr geehrte|guten tag|hallo|liebe)[^\n]*\n+", re.I)
_SIGN_OFF = re.compile(r"\n+\s*(mit freundlichen|freundliche|viele|beste|herzliche) gr(ü|ue)(ß|ss)e.*", re.I | re.S)


def split_letter(text: str) -> tuple[str, str, str]:
    """Greeting, main part and sign-off."""
    text = text.strip()
    hello, bye = _GREETING.match(text), _SIGN_OFF.search(text)
    core = text[hello.end() if hello else 0 : bye.start() if bye else len(text)]
    return (hello.group(0).strip() if hello else ""), core.strip(), (bye.group(0).strip() if bye else "")


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9+#]+", fold(text)))


def passages(text: str, most: int = 80) -> list[str]:
    """Sentences and bullet points long enough to say something."""
    lines: list[str] = []
    for line in text.replace("**", "").replace("\\n", "\n").splitlines():
        line = line.strip()
        wrapped = lines and len(lines[-1]) >= 80 and lines[-1][-1:] not in ".:!?" and not re.match(r"[•\x7f\uf0b7*-]", line)
        if wrapped or (lines and lines[-1] and re.match(r"[a-zäöü(]", line) and lines[-1][-1:] not in ".:!?"):
            lines[-1] += " " + line  # a PDF breaks lines in the middle of a sentence
        else:
            lines.append(line)
    parts = (
        re.sub(r"\s+", " ", x).strip(" -*•/\t") for x in re.split(r"\n|(?<=[.!?;])\s+|\s*[•\x7f\uf0b7]\s*|(?<=\w)-\s(?=[A-ZÄÖÜ])", "\n".join(lines))
    )
    return [x for x in dict.fromkeys(parts) if 4 <= len(x.split()) <= 45 and not x.startswith("###")][:most]


GENERIC = {
    "entwick",
    "erfahru",
    "unterst",
    "bereich",
    "studium",
    "student",
    "werkstu",
    "arbeite",
    "projekt",
    "aufgabe",
    "deutsch",
    "englisc",
    "kenntni",
    "moeglic",
    "unterne",
    "gemeins",
    "zusamme",
    "unserer",
    "unseren",
    "unseres",
    "verschi",
    "innovat",
    "einsatz",
    "praktis",
    "frankfu",
    "qualifi",
    "persoen",
    "person",
    "persone",
    "arbeit",
    "aufbau",
    "pflege",
    "abschlu",
    "beziehu",
    "ablaeuf",
    "kunden",
    "freude",
    "science",
    "begeist",
    "karrier",
    "interes",
    "aktuell",
    "spannen",
    "flexibl",
    "erstell",
    "digital",
    "prozess",
    "loesung",
    "technol",
    "modern",
    "umsetzu",
    "weitere",
}
SHORT_SKILLS = set("ki ai sql git aws sap bim api apis java rest llm nlp etl dax ux ui c c++ c# r".split())


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#]+", fold(text))
    return {w for w in words if w in SHORT_SKILLS or w in CLAIM_TERMS} | {w[:7] for w in words if len(w) >= 6 and w[:7] not in GENERIC}


def find_pairs(text: str, documents: str) -> list[Match]:
    """Passages that talk about the same rare things. Done in code: the small model paired lines almost at random."""
    wishes = passages(text)
    proofs = [x for x in passages(documents) if " | " not in x and not _LINK.search(x)]  # headings and contact lines prove nothing
    a, b = [_terms(x) for x in wishes], [_terms(x) for x in proofs]
    spread = {t: sum(t in x for x in a) + sum(t in x for x in b) for t in set().union(*a, *b)} if a and b else {}

    def weight(shared: set[str]) -> float:
        return sum((2.0 if t in CLAIM_TERMS or t in SHORT_SKILLS else 1.0) / spread[t] ** 0.5 for t in shared)

    ranked = sorted(((weight(x & y), i, k) for i, x in enumerate(a) for k, y in enumerate(b) if x & y), key=lambda r: (-r[0], r[1], r[2]))
    out: list[Match] = []
    covered: set[str] = set()
    used: set[int] = set()
    for score, i, k in ranked:
        new = (a[i] & b[k]) - covered
        if score < 0.75 or k in used or not new:
            continue
        used.add(k)
        covered |= a[i] & b[k]
        out.append(Match(wanted=wishes[i][:260], proof=proofs[k][:320]))
        if len(out) == 3:
            break
    return out


def about_the_offer(documents: str, offer: str) -> str:
    """For sales: only what describes the offer. A restaurant does not care about the sender's CV."""
    parts, want = passages(documents), _terms(offer)
    hit = [bool(_terms(x) & want) for x in parts]
    return "\n".join(x for i, x in enumerate(parts) if hit[i] or (i and hit[i - 1]))


# a line for applicants is no reason to write to somebody as a customer: "Werde auch du Teil unserer Familie"
_FOR_APPLICANTS = re.compile(
    r"\bwerde\w* (?:auch )?(?:du |sie )?(?:ein )?teil\b|\bbewirb|bewerb|karriere|\bwir suchen\b|verstärkung|\bm/w/d\b|stellenangebot|\bjobs?\b", re.I
)


def telling_quote(text: str, wish: str, industries: list[str], least: int = 1) -> str:
    """The sentence of the organisation that has most to do with what the user offers or needs."""
    kinds = fold(" ".join(industries))  # that a restaurant calls itself one says nothing, nor "Praxen" on the page of an "Arztpraxis"
    want = {w for w in _terms(wish) if w[:4] not in kinds}
    ranked = sorted((x for x in passages(text) if not _FOR_APPLICANTS.search(x)), key=lambda x: -len(_terms(x) & want))
    return ranked[0] if ranked and len(_terms(ranked[0]) & want) >= least else ""


_WE = [  # the ready-made sentences are written for one person; a company or a club speaks as "wir"
    ("darf ich mich", "dürfen wir uns"),
    ("Darf ich", "Dürfen wir"),
    ("darf ich", "dürfen wir"),
    ("Ich stelle", "Wir stellen"),
    ("schicke ich", "schicken wir"),
    ("bringe ich", "bringen wir"),
    ("stehe ich", "stehen wir"),
    ("kann ich", "können wir"),
    ("komme ich", "kommen wir"),
    ("frage ich", "fragen wir"),
    ("habe ich", "haben wir"),
    ("freue ich mich", "freuen wir uns"),
    ("Sie mir", "Sie uns"),
]
_ENQUIRY = ("ich habe eine Anfrage: ", "wir haben eine Anfrage: ")
_SOMEBODY = re.compile(r"\b(?:ich|wir|mir|mich|uns|unser\w*|mein\w*|man|sie|ihr|ihnen|wer|was|wo|wie|wann|welche\w*|gibt es)\b", re.I)
_WANTS = {  # typed in a hurry: "suche Wohnung in Kassel"
    "suche": "ich", "brauche": "ich", "benötige": "ich", "möchte": "ich", "will": "ich", "habe": "ich",
    "suchen": "wir", "brauchen": "wir", "benötigen": "wir", "möchten": "wir", "wollen": "wir", "haben": "wir",
}  # fmt: skip


def _said_by_somebody(text: str) -> str:
    """A search is typed as 'Klempner in Fulda, Wasserhahn tropft'. In a letter somebody has to say it."""
    if not text or _SOMEBODY.search(text) or text[-1] in "?!":
        return text
    first, _, rest = text.partition(" ")
    if first.lower() not in _WANTS:
        return f"{_ENQUIRY[0]}{text}"
    whole = re.match(r"(?:ein|zwei|drei|vier|\d|jemand|noch|dringend|etwas|einige|viele|neue)", rest, re.I)  # "suche Wohnung" lacks its article
    return f"{_WANTS[first.lower()]} {first.lower()}{'' if whole else ':'} {rest}"


def as_we(text: str) -> str:
    for one, many in _WE:
        text = text.replace(one, many)
    return text


_SEARCHING = re.compile(r"^(ideal|am liebsten|gesucht|(unsere |meine )?zielgruppe|passend|interessant)\b|^(wir|ich) suchen?\b", re.I)
_AND_SEARCH = re.compile(r"(,| und)\s+(wir |ich )?(suchen?|möchten?|wollen|will|brauchen?)\b[^.!?]*", re.I)


_ABOUT_ME = re.compile(r"^ich (bin|habe|studiere|arbeite|lerne|mache|kann)\b", re.I)
_CLAUSE = re.compile(r"[,;]?\s+(?:und\s+)?(?=ich (?:bin|habe|studiere|arbeite|lerne|mache|kann)\b)")  # "ich suche eine Stelle, ich bin Koch"


def for_recipient(text: str, mode: str) -> str:
    """The description was written for the search. 'Ideal sind Betriebe ohne Online-Buchung' must not stand in a letter to such a business."""
    if mode == "job_application":  # only what the sentence says about the person, not what they search for
        clauses = [c.strip() for x in _SENTENCE.split(text.strip()) for c in _CLAUSE.split(x)]
        about_me = [_AND_SEARCH.sub("", x).rstrip(" ,.") for x in clauses if _ABOUT_ME.search(x)]
        return " ".join(f"{x[:1].upper()}{x[1:]}." for x in about_me if len(x.split()) >= 3)
    if mode != "sales":
        text = _said_by_somebody(text.strip())
        return text if not text or text[-1] in ".!?…:" else f"{text}."
    kept = [_AND_SEARCH.sub("", x.strip()).rstrip(" ,") for x in _SENTENCE.split(text.strip()) if x.strip() and not _SEARCHING.search(x.strip())]
    kept = [x if x[-1] in ".!?" else f"{x}." for x in kept if len(x.split()) >= 3]
    return " ".join(kept) or text.strip()


def opening(pairs: list[Match], profile: TargetProfile, text: str) -> str:
    """Quotes the organisation word for word, so the first sentence is concrete and true."""
    job = profile.mode == "job_application"
    quotes = [m.wanted for m in pairs]
    if not job:
        needs = " ".join(profile.must_have)
        if profile.mode == "inquiry":  # a request quotes what it is about, or nothing: a random sentence would sound like a machine
            quotes.insert(0, telling_quote(text, needs or profile.offer_summary, profile.industries, 1 if needs else 2))
        else:
            quotes.insert(0, telling_quote(text, f"{profile.offer_summary} {needs}", profile.industries))
    for q in quotes:
        quote = re.sub(r"^[^:]{0,45}:\s*-?\s*", "", q).strip(" .-")
        if 4 <= len(quote.split()) <= 22 and not re.search(
            r"studier|studium|ausbildung|kenntnisse|vorhanden über|ausschließlich|\bkein"
            r"|\b(ggf|inkl|bzw|ca|z\. ?B)$|\b(leider|schlecht\w*|geschlossen)\b|\b\d{5}\b|\bnicht besonders\b|^(tel|fax|e-?mail)\b"
            r"|[·|]|^(sie (suchen|brauchen|moechten|möchten))\b|\?$",
            quote,
            re.I,
        ):
            where = (
                "in Ihrer Ausschreibung ist mir ein Punkt besonders aufgefallen"
                if job and not profile.from_map
                else "auf Ihrer Website habe ich gelesen"
            )
            return f"{where}: „{quote}“."
    return ""


def _made_up_about_them(sentence: str, about: str) -> bool:
    """'Sie suchen ...' must be covered by what was read about the organisation."""
    if _FIRST_PERSON.search(sentence) or not re.search(r"\b(Sie|Ihre?[nmrs]?)\b", sentence) or sentence.endswith("?"):
        return False
    words = [w[:6] for w in re.findall(r"[a-z]{6,}", fold(sentence)) if w not in {"suchen", "unterstuetzung", "moechten", "arbeiten", "bieten"}]
    return bool(words) and sum(w in fold(about) for w in words) / len(words) < 0.6


_EXPERIENCE = re.compile(r"\b(erfahr\w*|kenntnis\w*|vertraut|beherrsche|gearbeitet|gelernt|gebaut|entwickelt|trainiert)\b", re.I)


def _borrowed_experience(sentence: str, own: str, about: str) -> bool:
    """'Meine Erfahrung mit BIM': a skill from the posting that the user's documents do not mention."""
    if not (_FIRST_PERSON.search(sentence) and _EXPERIENCE.search(sentence)):
        return False
    skills = {w for w in _terms(sentence) if w in CLAIM_TERMS or w in SHORT_SKILLS}
    skills |= {fold(w) for w in re.findall(r"\b[A-ZÄÖÜ]{3,}\b", sentence)}
    have = set(re.findall(r"[a-z0-9+#]+", fold(own)))
    return bool(skills - have) or bool((_terms(sentence) & _terms(about)) - _terms(own))


def problems(body: str, own: str, context: str, about: str = "") -> list[str]:
    """Sentences that must not reach a recipient."""
    bad = unsupported_body_sentences(body, context)
    allowed = re.sub(r"\s", "", own.lower())
    for sentence in _SENTENCE.split(body):
        links = [re.sub(r"\s", "", m.lower()).rstrip(".,)") for m in _LINK.findall(sentence)]
        foreign_link = any(x not in allowed for x in links)
        made_up = bool(about) and _made_up_about_them(sentence, about)
        if foreign_link or made_up or _borrowed_experience(sentence, own, about) or _FALSE_PAST.search(sentence) or _PLACEHOLDER.search(sentence):
            bad.append(sentence.strip())
    return list(dict.fromkeys(bad))


def clean_title(title: str) -> str:
    """The job board cuts long titles in the middle of a word: go back to the last complete part."""
    t = title.strip()
    if not t.endswith(("...", "…")):
        return t
    t = t.rstrip(".… ")
    cut = max(t.rfind(w) for w in (" mit ", " im ", " in ", " für ", " – ", " - ", " | "))
    return t[:cut].strip() if cut > 12 else t.rsplit(" ", 1)[0]


def _first_sentence(text: str) -> str:
    return _SENTENCE.split(text.strip())[0].strip()


def _shorten(text: str, limit: int) -> str:
    out = ""
    for sentence in _SENTENCE.split(text):
        if len(out) + len(sentence) + 1 > limit:
            break
        out = f"{out} {sentence}".strip()
    return out


_PADDING = re.compile(
    r"\b(geeignet für|bereit, (meine|mindestens)|mit (diesen|meinen|meiner) (fähigkeiten|kenntnissen|erfahrung) (kann|bin)|"
    r"(fähigkeiten|kenntnisse|erfahrung) w(ird|erden) mir|"
    r"ich bin (mir )?(sicher|überzeugt), dass|meine fähigkeiten (bei|in|auf|zu)|komplexe probleme|wertvolle erkenntnisse|ermöglich\w* (es )?mir)\b",
    re.I,
)


def tighten(body: str) -> str:
    """Cuts empty phrases and bare lists of skills, as long as something concrete remains."""
    parts = [x.strip() for x in _SENTENCE.split(body) if x.strip()]
    solid = [x for x in parts if not _PADDING.search(x)]
    solid = solid if len(" ".join(solid).split()) >= 8 else parts
    told = [x for x in solid if x.count(",") < 5]
    return " ".join(told if len(" ".join(told).split()) >= 12 else solid)


def repair_words(body: str, own: str) -> str:
    """A small model sometimes misspells a word it copies: 'beschleichtigt' for 'beschleunigt'. Same beginning, same end,
    another middle: then the word from the user's documents is the right one. Nouns stay, 'Datenbankpflege' is no 'Datenpflege'."""
    known = {w for w in re.findall(r"[a-zäöüß]{9,}", own)}

    def fix(m: re.Match) -> str:
        word = m.group(0)
        if word in known:
            return word
        for right in known:
            start = next((i for i, (a, b) in enumerate(zip(word, right, strict=False)) if a != b), min(len(word), len(right)))
            rest, wanted = word[start:], right[start:]
            end = next((i for i, (a, b) in enumerate(zip(rest[::-1], wanted[::-1], strict=False)) if a != b), min(len(rest), len(wanted)))
            if start >= 6 and end >= 3 and 0 < len(rest) - end <= 5 and 0 < len(wanted) - end <= 5:
                return right
        return word

    return re.sub(r"(?<!\w)[a-zäöüß]{9,}(?!\w)", fix, body)


def _drop_guessed_expansions(body: str, own: str) -> str:
    """'Reaktions-Antwort-Gerät (RAG)': the document only says RAG, the long form was made up."""

    def fix(m: re.Match) -> str:
        return m.group(0) if fold(m.group(1)) in fold(own) else m.group(2)

    return re.sub(r"([\w-]*[a-zäöüß][\w-]*) \(([A-Z]{2,6})\)", fix, body)


def _after_comma(text: str) -> str:
    """'Guten Tag, Wir prüfen' is wrong in German."""
    small = r"^(Ich|Wir|Meine?[mnrs]?|Unser\w*|Bei|In|Im|Am|An|Auf|Für|Seit|Nach|Vor|Von|Mit|Wegen|Zum?|Zur|Der|Die|Das)\b"
    return re.sub(small, lambda m: m.group(1).lower(), text)


def _ended(sentence: str) -> str:
    return sentence if sentence[-1:] in tuple(".!?") else f"{sentence}."


def finish(
    letter: Letter,
    profile: TargetProfile,
    cand: Candidate,
    sender: str,
    pairs: list[Match],
    text: str = "",
    reach: list[str] | None = None,
    person: str = "",
) -> Draft:
    """Greeting, sign-off and the short variants need no model, and code makes no slips in names or numbers. person: who is written to."""
    job = profile.mode == "job_application"
    title = clean_title(cand.title or "")
    core = _SIGN_OFF.sub("", _GREETING.sub("", letter.body.strip())).strip()
    concept = get(profile.concept, profile.mode)
    we = concept.who in ("company", "group")
    occasion = cand.raw.get("occasion")
    first = opener(occasion, we) if occasion else opening(pairs, profile, text)
    if not first:
        first = f"ich interessiere mich für Ihre Stelle „{title}“." if job and title else ""
    ask_for = concept.ask or "Über eine Einladung zu einem Gespräch freue ich mich."
    call_for = concept.call
    if we:
        first, ask_for, call_for = first if occasion else first.replace("habe ich", "haben wir", 1), as_we(ask_for), as_we(call_for)
        core = core.replace(*_ENQUIRY, 1)
    answers, own_words = ([], []) if concept.says else notes_of(profile)
    if job:  # what the user wrote for this very purpose must not get lost
        own_words = [x for x in own_words if "? " not in x and len(_tokens(x) & _tokens(core)) < 0.5 * max(len(_tokens(x)), 1)]
        core = " ".join([core, *own_words]).strip()
    shown = pairs and len(_tokens(pairs[0].proof) & _tokens(core)) >= 0.7 * len(_tokens(pairs[0].proof))
    if job and pairs and not shown and len(core.split()) < 18:  # too much had to be cut: let the documents speak for themselves
        core = f"{core} Dazu passt aus meinem Lebenslauf: „{pairs[0].proof.rstrip(' .;,')}“.".strip()
    core = f"{core[:1].upper()}{core[1:]}" if first else _after_comma(core)
    core = "\n\n".join(x for x in (first, core, "\n".join(map(_ended, answers)), ask_for) if x)
    hello = "Sehr geehrte Damen und Herren," if job else greet(person)
    bye = "\n".join(["Mit freundlichen Grüßen", *([sender] if sender else []), *(reach or [])])
    me = f"Guten Tag, hier ist {sender}." if sender else "Guten Tag."
    regards = "Viele Grüße" + (f", {sender}" if sender else "")
    goal = concept.says or _first_sentence(for_recipient(profile.offer_summary, profile.mode) or profile.offer_summary)
    goal = goal.replace(*_ENQUIRY, 1) if we else goal
    goal = _ended(goal[:1].upper() + goal[1:])  # often typed in a hurry
    if job and profile.from_map:
        call = f"{me} {goal} {call_for}"
        note = f"Guten Tag, {_after_comma(goal)} Ich freue mich über einen kurzen Austausch. {regards}"
    elif job:
        about = f"Ihre Stelle „{title}“" if title else f"eine Stelle bei {cand.name}"
        call = f"{me} Ich interessiere mich für {about}. Ist sie noch offen, und an wen darf ich meine Unterlagen schicken?"
        note = f"Guten Tag, {about} passt gut zu dem, was ich suche. Ich freue mich über einen kurzen Austausch. {regards}"
    else:
        ask = call_for
        why = f" {spoken(occasion)}" if occasion else ""
        call = f"{me}{why} {goal} {ask}"
        note = f"{greet(person)} {_after_comma(goal)} {ask} {regards}"
    subject = letter.subject.strip() or f"{'Eine Idee für' if profile.mode == 'sales' else 'Anfrage an'} {cand.name}"
    if occasion:
        subject = headed(occasion)
    if job and profile.from_map:
        subject = "Initiativbewerbung"
    elif job and title:
        subject = f"Bewerbung als {title}"
    form = f"{hello}\n\n{_shorten(core, 520)}\n\n{bye}"
    return Draft(
        subject=subject,
        body=f"{hello}\n\n{core}\n\n{bye}",
        call_script=call,
        form_text=form,
        linkedin_text=note if len(note) <= 300 else _shorten(note, 300),
        claims_used=letter.claims_used,
    )


def _prompt(profile: TargetProfile, cand: Candidate, facts: OrgFacts | None, own: str, sender_name: str, pairs: list[Match]) -> str:
    research = facts.model_dump_json(exclude_none=True, exclude={"emails", "phones", "contact_form_url"}) if facts else "(no research available)"
    listing = "\n".join(f"- They: {m.wanted} | Sender: {m.proof}" for m in pairs) or "(none)"
    # the goal names wished fields; next to a posting the model mistook them for what the employer is looking for
    job = profile.mode == "job_application"
    goal = "" if pairs and job else f"Sender goal: {(for_recipient(profile.offer_summary, profile.mode) if job else '') or profile.offer_summary}"
    source = "(use only the pairs above)" if pairs else own or "(no documents uploaded)"
    return (
        f"Mode: {profile.mode}\nSender name: {sender_name}\n{goal}\n\n"
        f"Organisation: {cand.name}, {cand.city}\nPosting title: {cand.title or '-'}\nResearch: {research}\n\n"
        f"Verified pairs:\n{listing}\n\nSender documents:\n{source}"
    )


def write_message(
    profile: TargetProfile,
    cand: Candidate,
    facts: OrgFacts | None,
    user_chunks: list[Chunk],
    llm: LLMProvider,
    sender_name: str,
    language: str = "de",
    text: str = "",
    documents: str = "",
    reach: list[str] | None = None,
    quick: bool = False,
    person: str = "",
    proof: list[str] | None = None,
) -> Draft:
    """text: what was read about the organisation. documents: the user's full documents, to find the best proof in.
    reach: phone, email and website of the sender, put below the name. proof: proven statements of the company the user writes for."""
    answers, free = notes_of(profile)  # finish() puts the answers from the form into the message, word for word
    own = "\n---\n".join([c.text for c in user_chunks] + (["\n".join(free)] if free else []))
    if profile.mode == "sales":
        about = "\n".join(proof) if proof else about_the_offer(documents or own, profile.offer_summary)
        documents = own = "\n".join(x for x in (*free, about) if x.strip())
    if profile.mode == "inquiry" or (profile.mode == "sales" and len(own.split()) < 8 and not proof):
        # the request or the offer itself is the message: with nothing else to go on, a model would only embellish it
        wish = " ".join([for_recipient(profile.offer_summary, profile.mode), *(_ended(x.split("? ", 1)[-1].strip()) for x in free)]).strip()
        wish = get(profile.concept, profile.mode).says or wish
        return finish(
            Letter(subject=f"{'Anfrage an' if profile.mode == 'inquiry' else 'Eine Idee für'} {cand.name}", body=wish),
            profile,
            cand,
            sender_name,
            [],
            text,
            reach,
            person,
        )
    everything = "\n".join([own, documents, profile.offer_summary, *answers])
    pairs: list[Match] = []
    if text and (documents or own):
        pairs = find_pairs(text, documents or own)
    if profile.from_map and not pairs:  # nothing proven to write about: a model would invent experience
        about_me = for_recipient(profile.offer_summary, profile.mode) or for_recipient(profile.offer_summary, "inquiry")
        about_me = about_me.replace(_ENQUIRY[0], "ich möchte mich initiativ bei Ihnen bewerben: ", 1)
        child = re.search(r"\b(?:mein|unser)\w*\s+(?:Tochter|Sohn|Kind|Enkel)", profile.offer_summary, re.I)
        meet = "Gern kommen wir vorher einmal vorbei." if child else "Gern stelle ich mich bei Ihnen vor."
        body = " ".join([about_me, *(_ended(x) for x in free if "? " not in x), meet]).strip()
        return finish(Letter(subject="Initiativbewerbung", body=re.sub(r"\s+", " ", body)), profile, cand, sender_name, [], text, reach, person)
    if profile.mode == "job_application" and not (documents or own).strip():  # without a CV a model invents one: say what is known
        body = f"{for_recipient(profile.offer_summary, profile.mode)} Meine Unterlagen schicke ich Ihnen gern zu.".strip()
        applying = Letter(subject=f"Bewerbung als {clean_title(cand.title or '')}", body=body)
        return finish(applying, profile, cand, sender_name, [], text, reach, person)
    # proven passages only. The language model writes its version when there is time, but not in the name of a company: a small one
    # claimed "years of experience with energy storage" there. The occasion, the offer and checked facts are all such a letter needs.
    if quick or (profile.mode == "sales" and proof is not None):
        me = proof or (passages(about_the_offer(documents or own, profile.offer_summary)) if profile.mode == "sales" else [])
        body = f"{for_recipient(profile.offer_summary, profile.mode)} {' '.join(me[:2])}".strip()
        return finish(Letter(subject="", body=body), profile, cand, sender_name, pairs, text, reach, person)
    system = SYSTEM.format(language="German" if language == "de" else "English")
    user = _prompt(profile, cand, facts, own, sender_name, pairs)
    # first-person sentences may also mention facts about the organisation (e.g. "I read that you have 60 seats")
    context = f"{everything} {cand.name} {cand.city} {cand.title or ''} {facts.model_dump_json() if facts else ''} {text}"
    about = f"{text} {cand.name} {cand.title or ''} {facts.model_dump_json() if facts else ''}" if text else ""
    letter = llm.complete(system, user, Letter)
    bad = unsupported_claims(letter.claims_used, everything) + problems(letter.body, everything, context, about)
    if bad:
        retry = user + "\n\nThese statements are wrong or NOT supported by the sender documents. Remove them:\n- " + "\n- ".join(bad)
        letter = llm.complete(system, retry, Letter)
        unproven = [_tokens(c) for c in unsupported_claims(letter.claims_used, everything)]
        for sentence in _SENTENCE.split(letter.body):  # what is still wrong is cut out, sentence by sentence
            words = _tokens(sentence)
            invented = any(c and len(c & words) / len(c) >= 0.6 for c in unproven)
            if invented or problems(sentence, everything, context, about):
                letter.body = letter.body.replace(sentence, "").strip()
        letter.body = re.sub(r"^\s*(?:(?:Dies\w*|Damit|Dabei|Dadurch)\b[^.!?]*[.!?]\s*)+", "", letter.body)  # its reference was cut
        letter.body = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", letter.body))
        if len(letter.body.split()) < 8 and pairs and profile.mode == "job_application":
            letter.body = ""  # the verified passage stands in for it, see finish()
        elif len(letter.body.split()) < 8:
            raise LLMError("Nach dem Streichen unbelegter Aussagen blieb zu wenig Text übrig.")
    letter.body = repair_words(_drop_guessed_expansions(letter.body, everything), everything)
    if profile.mode == "job_application":
        letter.body = tighten(_SIGN_OFF.sub("", _GREETING.sub("", letter.body.strip())))
    return finish(letter, profile, cand, sender_name, pairs, text, reach, person)
