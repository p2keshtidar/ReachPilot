"""What exactly somebody asks for. 'Zahnarzt für Angstpatienten Mainz' names a kind of place, a detail and a town, and every one of them counts.

The words of a request are used up one after the other: first what belongs to the person who asks, then the town, then the kind of place. What is
left and is no filler is a detail that a good match has to show."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from reachpilot.embed import fold
from reachpilot.geo import _codes, at_town
from reachpilot.sources.exact import EXACT, MORE_WORDS, _pattern

# Words that say nothing about the place somebody looks for.
GROUPS = set(
    "frauen maenner herren damen kinder kinderen senioren jugendliche erwachsene anfaenger studenten studierende hunde katzen babys paare".split()
)
FILLER = set(
    """hause zuhause mitstreiter
    ich wir mir mich uns man du sie er es ihr ihm ihn ihnen sich der die das den dem des ein eine einen einem einer eines dies diese diesen
    dieser dieses jene welche welcher welches und oder aber auch noch nur schon sehr mal bitte gern gerne gerade am im in ins an auf aus
    ab bei beim bis durch fuer gegen mit nach ohne ueber um unter von vom vor zu zum zur zwischen als wie wo wer was wann warum ob dass
    wenn weil damit denn dann da dort hier ist sind war waren wird werden wurde worden hat haben hatte habe haette haetten kann koennen
    koennte koennten moechte moechten will wollen wollte soll sollen sollte sollten muss muessen darf duerfen brauche brauchen braucht
    suche suchen sucht gesucht finde finden findet gibt geben gebe mein meine meinen meinem meiner unser unsere unseren unserem unserer
    euer eure ihre ihren sein seine nicht kein keine keinen keiner jemand jemanden jemandem etwas alle alles viele viel mehr wenig weniger
    besten liebsten moeglichst ungefaehr circa ca etwa rund mindestens hoechstens maximal bzw zb usw etc hallo hi hey danke test the a of
    for near with and or to my our looking need machen macht mache lassen laesst lass gehen geht gehe kommen kommt komme nehmen nimmt
    nehme bekommen halten haelt sagen fragen fragt kaufen kaufe gekauft verkaufen verkaufe verkauft mieten miete vermieten vermiete
    vermietet leihen ausleihen leasen reparieren repariert reparatur reparaturen lernen lerne ueben spielen spiele essen trinken buchen
    buche reservieren bestellen anbieten biete bieten installieren einbauen einbau verlegen tauschen wechseln erneuern streichen
    renovieren sanieren reinigen putzen putzt pflegen behandeln beraten berate beratung helfen hilft hilfe schneiden faerben anmelden
    gruenden planen besuchen besichtigen feiern heiraten organisieren transportieren entsorgen abholen bringen fahren arbeiten ausstellen
    auftreten anfertigen bauen baue umbauen ausbauen abdichten abschleifen zeigen zeige stellen stelle her liefern beliefern anfragen
    erreichen kennenlernen gewinnen selbst spricht sprechen sprachig liegt steht passt passen einpacken installiert zugefallen kaputt
    ausgefallen geblieben umgestuerzt umgefallen geplatzt ueberflutet ueberschwemmt tropft leckt klemmt verstopft undicht springt startet
    fieber husten schnupfen halsschmerzen erkaeltung grippe entfernen entfernt beseitigen loswerden austauschen zahlen zahlt bezahlen
    abgebrochen zerkratzt eingeschlagen gestohlen geklaut gestorben verstorben quietschen quietscht pfeift klappert leer verpasst vergessen
    durchgesessen verwildert staendig ploetzlich komisch droht kuehlt heizt
    defekt gesprungen heute morgen uebermorgen gestern jetzt sofort bald spaeter frueh spaet dringend schnell schnellstmoeglich
    kurzfristig spontan immer oft manchmal montag dienstag mittwoch donnerstag freitag samstag sonntag montags dienstags mittwochs
    donnerstags freitags samstags sonntags wochenende wochentag januar februar maerz april mai juni juli august september oktober november
    dezember fruehjahr fruehling sommer herbst winter weihnachten ostern silvester ferien urlaub tag tage tagen woche wochen monat monate
    monaten jahr jahre jahren uhr stunde stunden minuten abend abends morgens mittags nachmittag nachmittags vormittag vormittags nachts
    einmal zweimal dreimal regelmaessig laengerfristig gut gute guten guter gutes besser beste bester toll tolle tollen super schoen
    schoene schoenen schoener schoenes nett nette netten nettes guenstig guenstige guenstigen guenstiger guenstiges billig billige
    preiswert preiswerte teuer zuverlaessig zuverlaessige serioes serioese erfahren erfahrene erfahrenen kompetent professionell
    professionelle klein kleine kleinen kleiner kleines gross grosse grossen grosser grosses neu neue neuen neuer neues alt alte alten
    alter altes naechste naechsten naechster passende passenden passender geeignete richtige verschiedene freundlich naehe umgebung
    umkreis region raum gegend stadt innenstadt zentrum viertel ort orte plaetze platz platzes adresse stadtteil bezirk kreis land euro
    eur cent geld preis preise kosten budget qm quadratmeter meter km kilometer prozent personen person leute leuten gaeste gaesten mann
    mitarbeiter zimmer termin termine angebot angebote anfrage auftrag auftraege problem thema firma firmen betrieb betriebe betrieben
    unternehmen laden laeden geschaeft geschaefte anbieter dienstleister dienstleistung service arbeit job sache sachen ding dinge idee
    projekt projekte lust interesse plan wunsch frage rat tipp empfehlung art moeglichkeit teil seite bild foto zeit zeitraum anfang ende
    sohn tochter soehne toechter mutter vater eltern oma opa bruder schwester familie partner freund freundin freunde frau herr kollege
    kollegen neben nahe gegenueber hinter lieferant lieferanten zulieferer spezialist spezialisten experte experten fachmann fachbetrieb
    meisterwerkstatt location locations
    chef lang lange langer langen langes drei vier fuenf sechs sieben acht neun zehn zwei eins beide erste ersten zweite dritte
    speaking speaks open close nearby good best cheap offen offene
    offener offenen geoeffnet geoeffnete oeffnungszeiten geschlossen sprechstunde sprechstunden sprechzeiten aufhaben nachts
    paar halbe ganze jungen maedchen klasse irgendwas irgendein irgendwo menschen maschine maschinen halle hallen tisch tische ware kunde
    kunden kundin""".split()
)
WIDE = {"anfaenger", "erwachsene", "erwachsenen", "kinder", "kindern"}  # nearly everybody is for them, and hardly anybody says so
BRANDS = set(
    """audi bmw citroen dacia fiat ford honda hyundai jaguar jeep kia landrover lexus mazda mercedes mini mitsubishi nissan opel peugeot porsche
    renault seat skoda smart subaru suzuki tesla toyota volkswagen volvo vw""".split()
)
SOFT = {
    "ruhig",
    "gemuetlich",
    "romantisch",
    "urig",
    "modern",
    "elegant",
    "rustikal",
    "zentral",
    "idyllisch",
    "stilvoll",
    "lebhaft",
    "gehoben",
    "laessig",
}
_OWN = re.compile(r"\b(?:unser\w*|mein\w*|eigen\w*)\s+(?:(?:neu|klein|alt|gross|jung|eigen|defekt|kaputt)\w*\s+)?[\w-]+")
_SELF = re.compile(r"\b(?:ich bin|wir sind|als)\s+(?:eine?\w*\s+)?(?:gelernte\w*\s+|ausgebildete\w*\s+)?[\w-]+(?:\s+(?:mit|in|aus)\s+[\w-]+)?")
_SEARCH = re.compile(r"\b(?:such\w*|sucht|brauch\w*|moecht\w*|gesucht|will|wollen)\b")
# "Café sucht Röster": the first one named is the one who asks
WHO_ASKS = re.compile(r"^\W*(?:\w+e[nrsm]?\s+)?[\w-]+(?:\s+(?:in|aus)\s+[\w-]+)?\s+(?:sucht|braucht|benoetigt|moechte|will|plant|bietet)\b")
_AMOUNT = re.compile(
    r"\b(?:ca\.?\s*)?\d[\d.,]*\s*(?:-|bis\s*\d+\s*)?\s*(?:euro|eur|€|qm|m2|quadratmeter\w*|km|kilometer|personen|person|gaeste\w*|leute\w*|zimmer\w*|"
    r"stunden|uhr|jahre\w*|jahr|kinder\w*|plaetze|stueck|prozent|%|klasse|wochen|tage|monate|mann|mitarbeiter\w*|teilnehmer\w*)?\b\.?"
)
# Words that lead several lives: in "Zahnarzt Essen" it is a town, in "Essen gehen" it is not.
_ALSO_WORDS = set(
    """essen halle hof regen singen werder wiesen linden berg wald bad garten brand bach feld kirchen haus stein burg ring see weil hagen haren hausen
    markt nord sued ost west mitte neustadt altstadt stadt dorf wasser sand gold stern kunst park bahn hafen schloss rom wien bar buch marl calw lage
    ulm lehrte norden rot rode bergen moers wesel leer hamm horn melle kiel bonn""".split()
)
_FIRST = {
    "halle",
    "frankfurt",
    "freiburg",
    "offenbach",
    "hanau",
    "ludwigshafen",
    "limburg",
    "neustadt",
    "marburg",
}  # known by a part of the full name
_STARS = ["ein", "zwei", "drei", "vier", "fuenf"]
_BIG = 5  # postal codes from which a town counts as well known


@dataclass
class Asked:
    kinds: list[str] = field(default_factory=list)  # exact kinds of places, "Kinderarzt"
    named: list[str] = field(default_factory=list)  # those of them that the text itself names
    others: list[str] = field(default_factory=list)  # kinds that only describe the need: "Steuerberater für Zahnärzte"
    town: str = ""
    details: list[str] = field(default_factory=list)  # in the user's own words
    soft: list[str] = field(default_factory=list)  # nice to have: "ruhig"
    beside: list[str] = field(default_factory=list)  # details that stand right beside the kind of place: "Kinderbuch Verlag"


@lru_cache(maxsize=1)
def _heads() -> dict[str, str]:
    """The end of a compound says what kind of place it is: Kinderbuch+verlag, Cocktail+bar. Empty: the goal knows the kind."""
    table = """
    Bar: bar bars pub pubs
    Cafe: cafe cafes
    Restaurant: restaurant restaurants lokal lokale
    Hotel: hotel hotels
    Verlag: verlag verlage
    Fotograf: fotograf fotografen fotografin
    Kita: kindergarten kindergaerten kita kitas
    Museum: museum museen
    Hochschule: hochschule universitaet
    Tierpension: pension pensionen
    Anwalt: anwalt anwaelte anwaeltin
    Arztpraxis: arzt aerzte aerztin praxis praxen klinik
    Fahrschule: fuehrerschein fuehrerscheine
    Sportverein: verein vereine club clubs klub mannschaft training
    Kino: kino kinos
    Einzelhandel: laden laeden shop shops geschaeft geschaefte haendler handel haus boutique markt fachgeschaeft
    -: unterricht kurs kurse kursus stunden stunde lehrer lehrerin trainer reparatur transport transporte transporter werkstatt werkstaetten
    -: versicherung versicherungen verleih vermietung reinigung behandlung massage therapie therapeut therapeutin beratung berater gutachter
    -: gutachten arbeiten montage installation einbau sanierung renovierung umzug umzuege umbau bau bauer studio studios salon schule schulen
    -: halle hallen raum raeume platz party feier fest hochzeit catering service dienst firma firmen betrieb betriebe agentur agenturen
    -: software drucke druck technik mechaniker monteur verlaengerung versand grosshandel grosshaendler haeuser heim heime wohnung wohnungen
    -: zimmer park parks"""
    out = {}
    for line in table.strip().splitlines():
        name, _, words = line.partition(":")
        out |= dict.fromkeys(words.split(), name.strip(" -"))
    return out


_SPORTY = re.compile(
    r"sport|ball|turn|schwimm|ruder|paddel|kanu|reit|ski|rad|lauf|tanz|kampf|box|ring|fecht|schuetz|kegel|golf|segel|surf|tauch|kletter|"
    r"hockey|rugby|athlet|fitness|judo|karate|tennis|schach|flieg|flug"
)


def head_kind(first: str, head: str) -> str:
    """What the end of a compound says: 'Radsportverein' is a sports club, 'Heimatverein' is none."""
    kind = _heads().get(head, "") if first else ""
    return "Verein" if kind == "Sportverein" and re.match(r"verein|club|klub", head) and not _SPORTY.search(first) else kind


def split_compound(word: str) -> tuple[str, str]:
    """'Kinderbuchverlag' -> ('kinderbuch', 'verlag'). Empty if there is no known end."""
    low = fold(word)
    for head in sorted(_heads(), key=len, reverse=True):
        if low.endswith(head) and len(low) - len(head) >= 3:
            first = low[: -len(head)].rstrip("-")
            return (re.sub(r"(?<=\w{4})(?<=[gtkdnhfe])s$", "", first) if len(first) > 4 else first), head
    return "", ""


@lru_cache(maxsize=1)
def _called() -> list[tuple[str, re.Pattern]]:
    from reachpilot.profile import _CALLED
    from reachpilot.sources.kinds import INDUSTRY_NAMES

    general = [n for n in INDUSTRY_NAMES if fold(n) not in EXACT]
    return [(n, re.compile(rf"(?<![\w-])(?:{_CALLED.get(n) or re.escape(fold(n)[:7]) + chr(92) + 'w*'})(?![\w-])")) for n in general]


GENERAL = {
    "Verein",
    "Sportverein",
    "Einzelhandel",
    "Handwerk",
    "Schule",
    "Arztpraxis",
    "Restaurant",
    "Club",
    "Hersteller",
    "Sporthalle",
    "Kita",
    "Bar",
}
GENERAL |= {
    "Fitnessstudio",
    "Hotel",
    "Gärtner",
    "Fahrradladen",
    "Bank",
    "Museum",
    "Hochschule",
    "Beratungsstelle",
    "Reinigung",
    "Cafe",
    "Kampfsportschule",
}


# the tax office in "Das Finanzamt hat mir geschrieben" is not what is looked for, and neither is the park in "Unsere Gärtnerei pflegt Parks"
OFFICES = set(
    """Finanzamt Jobcenter Zulassungsstelle Ausländerbehörde Jugendamt Sozialamt Gesundheitsamt Veterinäramt Zollamt Familienkasse Forstamt
    Stadtwerke Kammer Polizei Feuerwehr Krankenkasse""".split()
)
SIGHTS = {"Park", "Geldautomat", "Packstation", "Bücherschrank", "Aussichtspunkt", "Stadion"}
CLUBS = {"Chor", "Theatergruppe", "Karnevalsverein", "Heimatverein", "Naturschutzverein", "Imkerverein", "Wanderverein"}  # often one's own
VAGUE = {"Werkstatt", "Handwerk", "Einzelhandel", "Arztpraxis", "Verein", "Sportverein", "Schule", "Reinigung"}  # where the goal knows better


@lru_cache(maxsize=2000)
def kinds_in(low: str) -> tuple[tuple[str, int, int], ...]:
    """Every kind of place a folded text names, with its position. 'Schachverein' is a chess club and no longer any club."""
    low = re.sub(r"\b\d{1,2}(?:[:.]\d\d)? uhr\b", lambda m: " " * len(m[0]), low)  # nobody needs a clockmaker at 7 o'clock
    found = [(e.name, m.start(), m.end()) for e in [*EXACT.values(), *MORE_WORDS.values()] for w in e.words for m in _word(w).finditer(low)]
    taken = [(a, b) for _, a, b in found]
    for name, pattern in _called():
        for m in pattern.finditer(low):
            if not any(a < m.end() and m.start() < b for a, b in taken):
                found.append((name, m.start(), m.end()))
    found.sort(key=lambda x: (x[1], -(x[2] - x[1])))
    best: list[tuple[str, int, int]] = []
    for name, a, b in found:  # of several readings of one word the longest one wins, then the one that is spelled alike
        clash = next((i for i, (_, x, y) in enumerate(best) if x < b and a < y), None)
        if clash is None:
            best.append((name, a, b))
        elif (b - a, _alike(name, low[a:b])) > (best[clash][2] - best[clash][1], _alike(best[clash][0], low[a:b])):
            best[clash] = (name, a, b)

    def doubled(name: str, a: int) -> bool:  # "Volleyball Verein"
        return name in GENERAL and any(b + 1 == a and family(n) == family(name) and n not in GENERAL for n, _, b in best)

    return tuple((name, a, b) for name, a, b in best if not doubled(name, a))


def _alike(name: str, word: str) -> int:
    low = fold(name)
    return next((n for n in range(min(len(low), len(word)), 0, -1) if low[:n] == word[:n]), 0)


@lru_cache(maxsize=4000)
def _word(word: str) -> re.Pattern:
    return re.compile(_pattern(word))


@lru_cache(maxsize=4000)
def _known_codes(name: str) -> int:
    """How many postal codes a town has. 'Bad Homburg' is known although its full name is longer."""
    low, table = fold(name), _codes()[1]
    if low in table or " " not in low:
        return len(table.get(low, []))
    return sum(len(v) for k, v in table.items() if k.startswith(f"{low} "))


def town_in(text: str, is_town: Callable[[str], bool] = lambda name: True) -> str:
    """The town, also without 'in': 'Rohrbruch Notdienst Köln', 'mathe nachhilfe wiesbaden'. The last one that fits wins."""
    if start := leaving(text, is_town):
        return start
    return _town_in(text, is_town)


def with_district(text: str, town: str, is_district: Callable[[str, str], bool]) -> str:
    """'Zahnarzt in Berlin Neukölln' looks in Neukölln, and 'Frankfurt Höchst' is not the Höchst in the Odenwald."""
    if behind := re.search(rf"\b{re.escape(town)}[ ,-]+([A-ZÄÖÜa-zäöü][\wäöüß-]{{3,}})", text, re.I):
        name = behind[1].title() if behind[1].islower() else behind[1]
        if fold(name) not in FILLER and not kinds_in(fold(name)) and is_district(town, name):
            return f"{town}-{name}"
    before = re.search(rf"([A-ZÄÖÜa-zäöü][\wäöüß]+)[ -]{re.escape(town)}\b", text, re.I)
    if before and (name := before[1].title() if before[1].islower() else before[1]) and fold(name) not in FILLER and not kinds_in(fold(name)):
        if _is_big_town(name) and is_district(name, town):
            return f"{name}-{town}"
        if len(name) > 3 and is_district(town, name):  # "Bockenheim Frankfurt"
            return f"{town}-{name}"
    return town


def _is_big_town(word: str) -> bool:
    return word[:1].isupper() and (_known_codes(word) >= _BIG or fold(word) in _FIRST)


def leaving(text: str, is_town: Callable[[str], bool] = lambda name: True) -> str:
    """Whoever moves from Frankfurt to Berlin needs somebody in Frankfurt."""
    m = re.search(r"\b[Vv]on ([A-ZÄÖÜ][\wäöüß-]+(?: am Main)?) nach [A-ZÄÖÜ]", text)
    return m[1] if m and is_town(m[1]) else ""


def _town_in(text: str, is_town: Callable[[str], bool]) -> str:
    words = [w.strip(".,;!?()") for w in text.split()]
    for m in re.finditer(
        r"\b(?:in|bei|nahe|aus|um|nach)\s+((?:Bad |Sankt |St\. )?[A-ZÄÖÜ][\wäöüß-]+(?: (?:am|im|an der|ob der|vor der) [A-ZÄÖÜ]\w+| \(\w+\))?)", text
    ):
        if kinds_in(fold(m[1])) or (fold(m[1]) in FILLER and not _known_codes(m[1]) and fold(m[1]) not in _FIRST):
            continue
        if is_town(m[1]) and not re.search(r"(?:zeit|recht|bereich|firma|verein|jahr|monat|lage|raum|ruhe)$", m[1], re.I):
            return m[1]  # "in Ulm": behind such a word it is a town, whatever else the name can mean
    if text == text.lower() and (m := re.search(r"\b(?:in|bei|aus)\s+([a-zäöüß-]{3,})\b(?!\s+(?:und|oder))", text)):
        if fold(m[1]) not in FILLER and not kinds_in(fold(m[1])) and _known_codes(m[1]) and is_town(m[1].title()):
            return m[1].title()
    for n in (4, 3, 2, 1):
        for i in range(len(words) - n, -1, -1):
            name = " ".join(words[i : i + n])
            low = fold(name)
            empty = all(w in FILLER for w in low.split()) or (n == 1 and low in _ALSO_WORDS)  # "in der" is no town, although a map finds one
            if len(low) < 3 or empty or not re.match(r"^[^\W\d]", name) or kinds_in(low):
                continue
            codes = _known_codes(name) or _known_codes(name.title())
            if n > 1 and codes and (at_town(name) or is_town(name)):
                return name if name[:1].isupper() else name.title()
            if n == 1 and codes and i and name[:1].isupper() and kinds_in(fold(words[i - 1])) and at_town(name) and is_town(name):
                return name  # "an der Hochschule Kempten"
            if n == 1 and (codes >= _BIG or (low in _FIRST and low != "halle")) and is_town(name.title()):
                return name if name[:1].isupper() else name.title()
            if (
                n == 1
                and codes
                and i == len(words) - 1
                and i > 0
                and (name[:1].isupper() or text == text.lower())
                and at_town(name)
                and is_town(name.title())
            ):
                return name if name[:1].isupper() else name.title()
    return ""


def _without(low: str, names: list[str], whole: bool = False) -> str:
    """The text without these words. Of long words the beginning is enough: the goal 'Auftritt' knows 'Auftritte' too."""
    for part in {p for name in names for p in fold(name).split() if len(p) > 2 or whole}:
        end = r"" if whole or len(part) < 6 else r"[\w-]*"
        for m in re.finditer(rf"(?<![\w-]){re.escape(part if whole or len(part) < 6 else part[:-1])}{end}(?![\w-])", low):
            low = _blank(low, m.start(), m.end())
    return low


def _blank(low: str, a: int, b: int) -> str:
    return low[:a] + " " * (b - a) + low[b:]


_DONE = re.compile(r"\b(?:habe|haben|hat)\b[^.,;!?]*?\b(ge\w{3,}(?:en|t))(?=\s*(?:[.,;!?]|und\b|$))")


def asked(text: str, usual: list[str] = (), town: str = "", known: list[str] = (), place: str | None = None) -> Asked:
    """usual: the kinds of places the goal brings along. known: what the goal or the form say already, such as 'Platz für 80 Personen'. place: the
    kind of place that led to this goal, so it is what is looked for. None if nobody looks for a place, but for customers."""
    words = [(m[0], fold(m[0])) for m in re.finditer(r"[^\s,;:!?()\"„“]+", text)]
    low, raw = "", []  # the folded text and, for every position in it, the word it came from
    for word, folded in words:
        folded = folded.strip(".")
        raw += [word.strip(".")] * (len(folded) + 1)
        low += folded + " "
    low = re.sub(r"\b(\d+)[ -](?=sitzer)", r"\1-", low)
    out = Asked(town=town)
    if m := re.search(rf"\b([1-5]|{'|'.join(_STARS)})[ -]?sterne?n?\b-?", low):
        out.details.append(f"{_STARS.index(m[1]) + 1 if m[1] in _STARS else m[1]} Sterne")
        low = _blank(low, m.start(), m.end())
    whole = low
    for pattern in (_OWN, _SELF):
        for m in pattern.finditer(whole):
            if _SEARCH.search(whole) or pattern is _OWN:
                low = _blank(low, m.start(), m.end())
    asks = WHO_ASKS.match(low) or re.search(r"\b(?:und|ich|wir|die|der|das)\b.*\b(?:such|brauch|moecht|will|woll|gesucht)", low)
    if asks and (verb := list(_SEARCH.finditer(low))):
        low = " " * verb[-1].start() + low[verb[-1].start() :]  # "Ich töpfere Tassen und suche Läden": what counts comes after the verb
    for m in _DONE.finditer(fold(text)):  # "Ich habe einen Roman geschrieben"
        low = _without(low, [m[1]], whole=True)
    low = _without(low, re.split(r"[\s-]+", town), whole=True)
    for m in list(_AMOUNT.finditer(low)):
        if not re.match(r"\s*-?sitz", low[m.end() :]):
            low = _blank(low, m.start(), m.end())
    for m in list(re.finditer(r"\bselb(?:st|er) (?!ge(?!stalt)|mach|hab|werd)(\w{3,}en)\b", low)):
        out.details.append(f"selbst {raw[m.start(1)]}")  # "Trauringe selbst schmieden": who only sells them is no help
        low = _blank(low, m.start(), m.end())
    for m in list(re.finditer(r"\bneue?[nrs]? (patient|mandant|schueler)(?:en|innen)?\b", low)):  # "der noch neue Patienten nimmt"
        out.details.append(f"neue {dict(patient='Patienten', mandant='Mandanten', schueler='Schüler')[m[1]]}")
        low = _blank(low, m.start(), m.end())
    for m in list(re.finditer(r"\bnur fuer (frauen|damen|maenner|herren)\b", low)):  # "Frauen" alone stands on every website
        out.details.append(f"nur für {m[1].title().replace('Mae', 'Mä')}")
        low = _blank(low, m.start(), m.end())
    families, more, small = {family(u) for u in usual}, [], text == text.lower()
    spans, first = [], len(low)
    for name, a, b in kinds_in(low):
        behind_for = name != place and bool(re.search(r"\b(?:fuer|als)\s+(?:\w+\s+){0,2}$", low[:a]))
        same = name in (place, *usual) or not usual or family(name) in families or not family(name) or (usual == ["Einzelhandel"] and not behind_for)
        fits = same or any(family(name) in _NEAR.get(f, ()) for f in families)
        said = " ".join(dict.fromkeys(raw[i] for i in range(a, b)))
        with_it = _WITH.search(low[:a])
        if name in VAGUE and usual and name not in (place, *usual):
            low = _blank(low, a, b)  # "Lastenrad Werkstatt": the goal knows which sort of workshop is meant
        elif name not in (place, *usual) and (name in SIGHTS or (name in OFFICES and place is not None)):
            low = _blank(low, a, b)
        elif name in CLUBS and usual and name not in (place, *usual):
            out.others.append(said)  # "Probenraum für unseren Chor": whoever names choirs comes first
            low = _blank(low, a, b)
        elif out.kinds and name not in out.kinds and _BESIDE.search(low[:a]):
            out.others.append(said)  # "Café im Museum" is a café, and nobody wants to see all museums
            low = _blank(low, a, b)
        elif with_it and name not in out.kinds and (first < with_it.start() or ("stay" in families and name not in {*GENERAL, *usual})):
            out.details.append(said if said[:1].isupper() or small else name)  # "Hotel mit Sauna" is a hotel
            low = _blank(low, a, b)
        elif fits and not (behind_for and usual and name not in usual):
            again = name in out.kinds
            out.kinds.append(name)
            spans.append((a, b))
            first = min(first, a)
            exact = EXACT.get(fold(name))
            others_too = name not in usual and name not in GENERAL and ((usual and not same) or (exact and not exact.alone))
            if others_too or (exact and _possible(exact)):
                more += [u for u in usual if u not in more and may_have(u, exact)] if others_too else []  # a pub can have a bowling lane too
                more_than = bool(exact) and exact.says_more(low[a:b])
                if not ((again and not more_than) or said.startswith("einen ")):  # "einen Raum für"
                    out.details.append(said if said[:1].isupper() or small else name)
            elif own := _more_than(name, low[a:b], said, small):
                out.details.append(own)
            out.details += _from_where(said, name)
            low = _blank(low, a, b)
        elif name not in GENERAL:
            out.others.append(raw[a])
            low = _blank(low, a, b)
    out.named = list(dict.fromkeys(out.kinds))
    special = [k for k in out.kinds if k not in GENERAL]
    out.kinds = list(dict.fromkeys([*(special or out.kinds), *more]))
    low = _without(low, known)
    _details(low, raw, out, usual, small, spans)
    if "Fitnessstudio" in (out.kinds or usual) and re.search(r"nur für (?:Frauen|Damen)", " ".join(out.details)):
        out.kinds = ["Frauen-Fitness", "Fitnessstudio"]
    if "Werkstatt" in (out.kinds or usual) and any(fold(d).split()[0] in BRANDS for d in out.details):
        out.kinds = ["Werkstatt", "Autohaus"]  # the garage of a brand belongs to its dealer
    return out


def _from_where(said: str, kind: str) -> list[str]:
    """'Persischer Supermarkt' is an oriental one, and a Persian one at that."""
    from reachpilot.food import kitchens_in  # knows the kinds of places already

    m = re.match(r"([^\W\d_]{3,}isch)(?:e[rsnm]?)?\s", said, re.I)
    return [m[1].capitalize()] if m and not fold(kind).startswith(fold(m[1])[:4]) and kitchens_in(f"{m[1]}es Restaurant") else []


def may_have(usual: str, exact) -> bool:
    """A restaurant may have a bowling lane, a museum has no indoor playground, and "any shop" is nobody in particular."""
    if usual in ("Einzelhandel", "Museum", "Zoo", "Freizeitpark", "Theater", "Kino"):  # nobody books a balloon at the zoo
        return False
    if exact and exact.name in ("Skigebiet", "Rodelbahn", "Stadion", "Pferderennbahn", "Calisthenics"):  # no club has a mountain
        return False
    return (exact and not exact.alone) or usual == "Eventlocation" or family(usual) in ("food", "stay", "sport", "fun")


def _possible(exact) -> bool:
    """Some places the map files under this kind only may have it: a tattoo studio and piercings."""
    return any('"name"' not in r for r in exact.rules if r not in exact.sure)


def has_to_show(kind: str) -> bool:
    exact = EXACT.get(fold(kind))
    return bool(exact) and _possible(exact)


def is_all_of(kind: str, word: str) -> bool:
    """Whether the kind of place answers the word completely: an orthodontist 'Zahnspange', but a dancing school not 'Salsa'."""
    return not _more_than(kind, word, word, True)


# the first half of "Fachgeschäft" and "Stadthalle"
_SAYS_NOTHING = set("fach auto haus privat gross klein senioren alten stadt pflege turn sport mehrzweck kranken lokal tages".split())


def _more_than(kind: str, word: str, own: str, small: bool) -> str:
    """'Salsa' says more than 'Tanzschule', 'Katzenpension' more than 'Tierpension'. 'Zahnärztin' does not say more than 'Zahnarzt'."""
    first, _ = split_compound(word)
    if exact := EXACT.get(fold(kind)):
        return (own if not small else own.title()) if exact.says_more(word) else ""
    if (more := MORE_WORDS.get(fold(kind))) and more.said_in(word):
        return (own if not small else own.title()) if more.says_more(word) else ""
    behind = re.sub(r"^(?:en|er|n|s)(?=\w{4})", "", word[len(kind) :]) if word.startswith(fold(kind)[: max(6, len(kind) - 1)]) else ""
    empty = behind in FILLER or behind in ("karten", "tickets", "besuch", "suche", "naehe", "kette", "ketten")
    if len(behind) >= 5 and not empty and not any(behind.startswith(h) for h in _heads() if len(h) > 3):
        return own if not small else own.title()  # "Brauereibesichtigung" wants to see more than a brewery
    if not first or _alike(kind, first) >= 3 or first in _SAYS_NOTHING:
        return ""
    return next((own[:n] for n in range(3, len(own)) if fold(own[:n]) == first), "").title()


def _details(low: str, raw: list[str], out: Asked, usual: list[str], small: bool, spans: list[tuple[int, int]] = ()) -> None:
    """small: somebody who writes everything in small letters gives no hint which words are nouns."""
    phrase: list[str] = []
    begin = end = -9

    def close() -> None:
        if phrase:
            out.details.append(" ".join(phrase))
            if any(b + 1 == begin or a == end + 1 for a, b in spans):
                out.beside.append(out.details[-1])
        phrase.clear()

    for m in re.finditer(r"\S+", low):
        word, own = m[0], raw[m.start()]
        own = f"{own}-Sitzer" if re.match(r"\d+-sitz", word) else own
        stem = re.sub(r"(?:e[nrsm]?|s)$", "", word) if len(word) > 5 else word
        if stem in SOFT or word in WIDE:
            out.soft.append(own)
            close()
            continue
        first, head = split_compound(word)
        kind = head_kind(first, head)
        named = any(k not in GENERAL for k in out.kinds)
        if kind and (kind in usual or not usual or family(kind) in {family(u) for u in usual}):
            out.kinds = out.kinds if named else [kind]  # "Cocktailbar": a bar, and the cocktails are the detail
            own = next((own[:n] for n in range(3, len(own)) if fold(own[:n]) == first), own).title() if own[:1].isupper() or small else own
            word = first
        coming = raw[m.end() + 1][:1] if m.end() + 1 < len(raw) else ""  # "bodengleiche Dusche": the small word belongs to the noun behind it
        bent = own[:1].islower() and coming.isupper() and len(word) > 4 and bool(re.search(r"e[nrsm]?$", word))
        dull = word in FILLER or (stem in FILLER and word not in GROUPS) or word in _heads() or re.fullmatch(r"\d*-?jaehrig\w*|fach", word)
        level = bool(re.fullmatch(r"[abc][12]", word))  # "Deutsch B2"
        if dull or not (level or re.search(r"[a-z]{2}|\d{2}", word)) or (not small and not bent and _is_verb(own, word)):
            close()
            continue
        if phrase and (m.start() - end > 1 or not _belongs(phrase[-1], own) or fold(phrase[-1]) in ("bio", "oeko")):
            close()  # "Bio Eier" are organic, and they are eggs
        begin = begin if phrase else m.start()
        phrase.append(own)
        if word != m[0]:  # the first half of "Kinderbuchverlag"
            out.beside.append(own)
        if bent and (after := re.match(r"\s(\S+)", low[m.end() :])) and after[1] in FILLER:  # "maschinelles Lernen"
            phrase.append(raw[m.end() + 1])
        end = m.end()
    close()
    if sum(bool(_LANGUAGE.fullmatch(fold(d))) for d in out.details) > 1:  # "Arabisch Deutsch": everybody here does the German half
        out.details = [d for d in out.details if fold(d) != "deutsch"]
    plain = (re.sub(r"(?<=isch)(?:sprachig\w*|e[rsnm]?)$", "", d) for d in out.details)  # "türkischsprachiger" and "türkischer" ask for "türkisch"
    # a second town is no wish: "Umzug von Frankfurt nach Berlin"
    out.details = [d for d in dict.fromkeys(plain) if not re.fullmatch(r"[\d.\s-]+", d) and not _is_big_town(d)][:4]


_WITH = re.compile(r"\b(?:mit|with)\s+(?:\w+\s+){0,3}$")
_BESIDE = re.compile(
    r"\b(?:[ai]m|beim|(?:in|an|bei|hinter|vor|ueber|unter) (?:de[rnm]|einem|einer)|neben(?: de[rm]| einem| einer)?|nahe(?: de[rm]| am| beim)?|"
    r"gegenueber(?: vo[nm])?(?: de[rm])?|naehe(?: des| vo[nm]| zu[mr])?(?: de[rm]| eine[mrs])?)\s+(?:\w+e[nrsm]?\s+)?$"
)
_ENGLISH_WORDS = set(
    "english turkish arabic russian french spanish italian polish persian ukrainian greek portuguese chinese kosher vegan halal".split()
)
_LANGUAGE = re.compile(r"\w{3,}isch|deutsch|farsi|dari|hindi|urdu|latein")


def _belongs(before: str, word: str) -> bool:
    """'Jiu Jitsu', 'Hot Stone' and 'kostenlosen Deutschkurs' are one thing, 'Rohrbruch Notdienst' are two."""
    return before[:1].islower() or (len(before) <= 6 and len(word) <= 6)


def is_filler(word: str) -> bool:
    """'mit Läden' and 'mit Terminen' ask for nothing a place could show."""
    return all(w in FILLER or w in _heads() for w in fold(word).split())


def _is_verb(own: str, low: str) -> bool:
    """A word in small letters inside a sentence: verbs and adverbs, but not 'persisch', 'türkischsprachig' or 'glutenfrei'."""
    if re.search(r"[A-Z]", own) or low in _ENGLISH_WORDS:  # "iPhone"
        return False
    told = r"(?:isch|sprachig|frei|gerecht|los|lich|bar|mobil|farben|tauglich|beglaubigt|beeidigt|vereidigt|zertifiziert|anerkannt)(?:e[rsnm]?)?$"
    return own[:1].islower() and not re.search(told, low)


_NEAR = {
    "food": ("fun", "culture", "sport"),
    "fun": ("culture", "sport", "food", "course"),
    "culture": ("fun", "sport", "food"),
    "sport": ("fun", "course", "health"),
    "course": ("sport", "fun", "school", "shop"),
    "craft": ("shop", "rental"),
    "shop": ("craft", "food"),
    "rental": ("shop", "craft", "fun", "sport"),
    "health": ("shop", "social", "sport"),
    "social": ("health", "school", "culture"),
    "school": ("course", "social"),
    "stay": ("culture", "fun"),
    "pets": ("shop", "health"),
}
_FAMILY = {
    "shop": "bureau_de_change post_office internet_cafe car_wash",
    "food": "restaurant cafe bar pub fast_food biergarten ice_cream nightclub canteen food_court hookah_lounge",
    "health": "doctors dentist clinic hospital pharmacy veterinary",
    "school": "school kindergarten university college childcare library",
    "course": "music_school dancing_school language_school driving_school prep_school cooking_school sailing_school surf_school swimming_school",
    "culture": "theatre cinema arts_centre events_venue conference_centre studio museum gallery zoo theme_park attraction concert_hall music_venue "
    "planetarium observatory aquarium archive monastery viewpoint",
    "social": "community_centre townhall place_of_worship social_facility",
    "rental": "car_rental boat_rental bicycle_rental canoe_hire car_sharing",
    "pets": "animal_training animal_boarding animal_shelter pet pet_grooming",
    "stay": "hotel hostel guest_house apartment motel camp_site chalet caravan_site alpine_hut",
    "fun": "bowling_alley escape_game miniature_golf indoor_play trampoline_park amusement_arcade water_park ice_rink dance playground "
    "swimming_area sauna public_bath park garden",
}
_BY_VALUE = {v: f for f, values in _FAMILY.items() for v in values.split()}


@lru_cache(maxsize=2000)
def family(kind: str) -> str:
    """What sort of place it is: a sports club can replace a gym, a bakery cannot replace a tax adviser."""
    from reachpilot.sources.kinds import osm_filters
    from reachpilot.sources.tiles import conditions

    for rule in osm_filters([kind], []):
        if fold(kind) in EXACT and '"name"' in rule:
            continue  # found by its name alone: that says nothing about the sort of place
        for key, _, value, _ in conditions(rule):
            plain = re.findall(r"[a-z_]{3,}", value)
            if hit := next((_BY_VALUE[v] for v in plain if v in _BY_VALUE), ""):
                return hit
            if key in ("sport", "club", "leisure"):
                return "sport"
            if key in ("shop", "craft", "office"):
                return key
            if key.startswith("healthcare"):
                return "health"
            if key == "social_facility":
                return "social"
    rules = EXACT[fold(kind)].rules if fold(kind) in EXACT else ()  # "Strandbar" has no value of its own, but it is looked for among the bars
    bases = {base for base, rule in _BASES.items() if any(r.startswith(rule) for r in rules)}
    return bases.pop() if len(bases) == 1 else ""


# where a name is looked for, see WHERE in exact.py
_BASES = {"food": '["amenity"~"^(restaurant', "school": '["amenity"~"^(school', "stay": '["tourism"~"^(hotel', "health": '["amenity"~"^(doctors'}
