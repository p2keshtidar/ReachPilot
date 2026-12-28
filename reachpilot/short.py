"""'Facharzt für Orthopädie', 'Studio für Tattoos', 'Laden für Angelbedarf': a general word, and behind "für" what it is about. The rest of the
app knows the short name of the same thing: 'Orthopäde', 'Tattoostudio', 'Angelladen'.

Only names that are known are put together. 'Steuerberater für Zahnärzte' and 'Raum für 30 Personen' stay as they are."""

import re
from collections.abc import Iterator
from functools import lru_cache

from reachpilot.embed import fold
from reachpilot.spelling import mended

# the general word, folded: how the short names end that say the same
_ENDS = """
facharzt fachaerztin fachaerzte arzt aerztin aerzte praxis facharztpraxis arztpraxis: arzt praxis
klinik fachklinik zentrum fachzentrum ambulanz: klinik zentrum
therapeut therapeutin therapeuten: therapeut
fachgeschaeft spezialgeschaeft geschaeft laden shop fachhandel fachhaendler haendler fachmarkt: laden geschaeft haendler shop
werkstatt meisterwerkstatt fachwerkstatt spezialwerkstatt: werkstatt
studio salon: studio salon
schule kurs unterricht lehrer lehrerin: schule kurs unterricht lehrer
club klub verein: verein club
agentur: agentur
buero: buero
pension heim: pension heim
verleih vermietung: verleih vermietung
gutachter gutachterin sachverstaendiger sachverstaendige: gutachter
fachbetrieb meisterbetrieb handwerksbetrieb handwerker betrieb fachfirma firma unternehmen dienst service: firma betrieb dienst service bau
spezialist spezialistin spezialisten experte expertin experten fachmann fachfrau fachleute profi profis anbieter:
"""
_END_OF = {head: tuple(ends.split()) for line in _ENDS.strip().splitlines() for heads, _, ends in [line.partition(":")] for head in heads.split()}
# with a thing behind them that nobody knows they are left out: "Spezialist für Knieoperationen"
_SAY_NOTHING = {head for head, ends in _END_OF.items() if not ends} | {"fachbetrieb", "fachfirma"}
_PLAIN = {  # and these lose what every one of them says
    "facharzt": "Arzt", "fachaerztin": "Ärztin", "fachaerzte": "Ärzte", "facharztpraxis": "Praxis", "fachklinik": "Klinik",
    "fachgeschaeft": "Geschäft", "spezialgeschaeft": "Geschäft", "meisterwerkstatt": "Werkstatt", "fachwerkstatt": "Werkstatt",
}  # fmt: skip
_FOR = re.compile(r"\b([^\W\d_][\w-]+)\s+für\s+(?:(?:den|die|das|der|dem|alle|alte|alten|gute|kaputte|neue|gebrauchte)\s+)?(?=[^\W\d_])", re.I)
_FACH = re.compile(r"\b(?:Facharzt|Fachärztin|Fachärzte|Facharztpraxis|Fachklinik|Fachgeschäft)\b(?!\s+für)", re.I)
_OFFERS = re.compile(  # "Ich bin Facharzt für", "unser Studio für", "Stelle als Fachärztin für", "Software für Fachgeschäfte für"
    r"\b(?:als|bin|sind|ist|waere|wird|werden|heisst|unser\w*|mein\w*|euer|eure\w*|fuer|an|von|vom)\s+(?:(?:ein\w*|de[rmn]|die|das|\w+e[nrsm]?)\s+)?$"
)
_AND = re.compile(r"\b([^\W\d_][^\W\d_]+)- (und|&|oder|sowie) ([^\W\d_]{5,})")  # "Straf- und Verkehrsrecht" is Strafrecht too
_ENDS_IT = """werkstatt werkstätten laden geschäft geschaeft shop studio schule verein club verleih vermietung praxis arzt ärztin aerztin händler
    haendler markt haus platz bahn halle bar reparatur reinigung service dienst bau bauer berater beratung agentur makler hof park bad
    garten""".split()
_TWO = re.compile(rf"(?<![\w-])([^\W\d_]{{3,}}) ((?:{'|'.join(_ENDS_IT)})\b)", re.I)  # written apart: "Fahrrad Werkstatt", "Haus Arzt"
_SHARED = tuple(  # what two words can share at their end
    """recht krankheiten medizin heilkunde laden geschaeft markt handel haendler praxis arzt therapie bau technik betrieb reinigung reparatur
    werkstatt schule kurs unterricht verein club verleih vermietung pflege beratung berater betreuung versicherung waren arbeiten installation
    montage planung entsorgung transport service dienst raum saal platz halle haus heim feier hotel bar cafe restaurant kueche moebel kleidung
    mode schuhe spiele instrumente geraete anlagen druck kauf abholung lieferung turnen schwimmen gruppe treff zentrum""".split()
)
_PEOPLE = re.compile(r"(?:aerzte|anwaelte|eure|ologen|iker|isten|meister|macher|bauer|baecker|makler|berater|haendler)n?$")


def _bases(word: str) -> Iterator[str]:
    """'motorraeder' -> 'motorrad', 'tattoos' -> 'tattoo', 'umzuege' -> 'umzug': how a word stands in front of another one."""
    ends = [word, *(word[: -len(e)] for e in ("er", "en", "e", "n", "s") if word.endswith(e) and len(word) - len(e) > 2)]
    for w in dict.fromkeys(ends):
        yield w
        last = max(w.rfind(x) for x in ("ae", "oe", "ue"))
        if last >= 0:
            yield w[: last + 1] + w[last + 2 :]
    if word.endswith("ung"):  # "Werbung": die Werbeagentur
        yield f"{word[:-3]}e"


@lru_cache(maxsize=2000)
def _together(thing: str, head: str) -> tuple[str, str]:
    """'tanz', 'schule' -> ('tanz', 'schule'), if that is a kind of place somebody has written down. The first half and the rest."""
    from reachpilot.named import VAGUE, kinds_in

    for base in _bases(thing):
        for end in _END_OF[head]:
            for between in ("", "s", "n", "-"):
                name = f"{base}{between}{end}"
                if any(k not in VAGUE and a == 0 and b == len(name) for k, a, b in kinds_in(name)):
                    return base, between + end
    return "", ""


def _as_written(first: str, base: str) -> str:
    return next((first[:n] for n in range(len(first), 0, -1) if fold(first[:n]) == base), base.capitalize() if first[:1].isupper() else base)


def _both(m: re.Match) -> str:
    """'Obst- und Gemüseladen' -> 'Obstladen und Gemüseladen'"""
    low = fold(m[3])
    end = max((e for e in _SHARED if low.endswith(e) and len(low) - len(e) > 2), key=len, default="")
    own = next((m[3][n:] for n in range(len(m[3])) if end and fold(m[3][n:]) == end), "")
    return f"{m[1]}{own} {m[2]} {m[3]}" if own else m[0]


def _in_one(m: re.Match) -> str:
    """'fahrrad werkstatt' -> 'fahrradwerkstatt', if that is a kind of place and the two words are none already."""
    from reachpilot.named import VAGUE, kinds_in

    one, two = fold(m[1] + m[2]), f"{fold(m[1])} {fold(m[2])}"
    known = any(k not in VAGUE and a == 0 and b == len(one) for k, a, b in kinds_in(one))
    if not known or any(k not in VAGUE and a == 0 and b == len(two) for k, a, b in kinds_in(two)):
        return m[0]
    return m[1] + m[2].lower()


def short(text: str) -> str:
    """The same request with the short name, where there is one. Whoever offers something or looks for a job keeps the own words."""
    from reachpilot.named import EXACT, MORE_WORDS, VAGUE, has_to_show, kinds_in

    text = _TWO.sub(_in_one, _AND.sub(_both, text))
    m = _FOR.search(text)
    head = fold(m[1]) if m else ""
    if head not in _END_OF or _OFFERS.search(fold(text[: m.start()])):
        return _FACH.sub(lambda x: x[0] if _OFFERS.search(fold(text[: x.start()])) else _PLAIN[fold(x[0])], text)
    before, behind = text[: m.start()], text[m.end() :]
    first = re.match(r"[\w-]+", behind)[0]
    low = fold(behind)
    known = next(((k, b) for k, a, b in kinds_in(low) if a == 0 and k not in VAGUE), None)
    if known and not _PEOPLE.search(fold(first)):
        kind, words = EXACT.get(fold(known[0])) or MORE_WORDS.get(fold(known[0])), len(low[: known[1]].split())
        said = re.match(rf"\S+(?:\s+\S+){{{words - 1}}}", behind)[0].rstrip(".,;:!?")  # one letter can become two, so the words are counted
        own = has_to_show(known[0]) or (kind and kind.says_more(low[: known[1]]))  # what a match has to show is asked in the user's own words
        return f"{before}{said if own else known[0]}{behind[len(said) :]}"
    if first[-1] != "-" and (name := _together(fold(first), head))[0]:
        return f"{before}{_as_written(first, name[0])}{name[1]}{behind[len(first) :]}"
    if head in _SAY_NOTHING and not re.match(r"(?:mein|unser|dein|euer|eure|ein|jed|all)", low):  # "Fachmann für mein Haus" looks for no house
        return before + behind
    return f"{before}{_PLAIN[head]}{text[m.end(1) :]}" if head in _PLAIN else text


def in_short(text: str) -> str:
    """What the app reads: the typing errors corrected, and the short name where there is one."""
    return short(mended(text))
