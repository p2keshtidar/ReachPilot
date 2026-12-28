"""Does a page say it? A wish in the words of a person against the words of a website: 'Geigenunterricht' is met by 'Violine', 'Angstpatienten'
by 'Behandlung unter Lachgas'. Only words that really stand on the page count, and the page is quoted."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
from pathlib import Path

from reachpilot.embed import fold
from reachpilot.sources.exact import EXACT

_END = re.compile(r"(?:innen|erin|ern|en|er|es|em|in|e|n|s)$")
_NOT = re.compile(r"\b(?:kein\w*|nicht(?! nur)|(?<!oder )ohne|weder|leider)\b(?:\W+\w+){0,3}\W*$")
# "Hunde sind nicht erlaubt"
_NOT_AFTER = re.compile(r"^(?:\W+\w+){0,4}?\W+(?:nicht (?!nur)\w+|verboten|untersagt|unerwuenscht|not allowed|not permitted)\b")
_FORBIDDEN = re.compile(
    r"^\w*(?:\W+\w+){0,6}?\W+(?:nicht (?:erlaubt|gestattet|zugelassen|moeglich|erwuenscht|willkommen|mitgebracht)|verboten|untersagt|"
    r"unerwuenscht|not allowed|not permitted)\b"
)
_BEFORE = re.compile(r"(?:ge|be|ver|er|ent|zer)$")  # "gegruendet" is no "Gruendung"
# "locken neue Kunden", "vereint Lösungen": as things they are written with a capital letter
_ALSO_VERBS = {"locken", "wolle", "reifen", "band", "sucht", "vereine", "verein"}
_CASTLE = re.compile(r"schloss|burg|schloesser|burgen")  # "zehn Minuten vom Schloss" is no feast in the castle: it has to be the place itself
_CASTLE_ITSELF = re.compile(
    r"schloss(?:hotel|saal|hof|garten|restaurant|kapelle|keller|gut|cafe|gastronom)|(?:wasser|jagd)schloss|burg(?:hof|saal|hotel|restaurant|kapelle|"
    r"gastronom)|ritter(?:saal|gut)|guts(?:hof|haus)|herrenhaus"
)
_WITHIN = re.compile(r"\b(?:im|in (?:unser\w*|ein\w*|der|dem)|unser\w*|auf (?:der|dem|unser\w*))\s+(?:[\w-]+\s+){0,2}$")
_NEARBY = re.compile(
    r"\b(?:zu[mr]?|vom|des|am|unweit|blick\w*|besuch\w*|nahe|naehe|unterhalb|gegenueber|minuten|meter|kilometer|km|fuss\w*|besichtig\w*)\b"
    r"[^.]{0,28}$"
)
# what belongs to a house or not: "Hallenbad in Wittenhofen" is not the pool of a guest house in Illmensee
_OF_A_HOUSE = re.compile(r"(?:\w*pool|schwimmbad|schwimmbecken|hallenbad|sauna|wellness|spielplatz|tennisplatz|bowlingbahn|kegelbahn)")
_ELSEWHERE = re.compile(r"^(?:\W+\w+){0,2}?\W+(?:vorbei|entfernt|entfernung)\b|^(?:\W+\w+){0,1}?\s+in der (?:naehe|umgebung)\b")
_IN_A_TOWN = re.compile(r"^\W*in\s+(?!\w*(?:qualität|größe|regie|lage)\b)[A-ZÄÖÜ][a-zäöüß]{3,}")
_PAST_IT = re.compile(r"\b(?:vorbei an|vorbei am|entlang|neben|hinter|gegenueber|eintritt\w* (?:in|ins|zum|fuer))\b[^.]{0,30}$")
_PUBLIC = re.compile(r"(?:bad|pool|sauna|platz|bahn) in (?!\w*(?:qualität|größe|regie|lage)\b)[A-ZÄÖÜ][a-zäöüß]{3,}")
_FAIRS = "frankfurt|hannover|koeln|leipzig|muenchen|stuttgart|nuernberg|duesseldorf|essen|berlin|hamburg|dortmund"
# The word is there, but the words around it say that something else is meant. The wish, then what stands in front of it or behind it.
_ASIDE = [
    (re.compile(wish), re.compile(before), re.compile(behind))
    for wish, before, behind in (
        # what a hotel near the fair says about its place
        (
            r"messen?",
            rf"(?:minuten|naehe|\bnahe\b|entfernt|erreich|bahnhof|flughafen)[^.]{{0,50}}$|\b(?:city|ausserhalb von|(?:{_FAIRS})(?:er)?)\s+$",
            rf"^.{{0,30}}(?:minuten|naehe|\bnahe\b|entfernt|erreich|bahnhof|flughafen)|^\s+(?:{_FAIRS})\b|^-?\s*(?:besucher|gaeste|reisende|aussteller)",
        ),
        # the coffee a guest gets
        (
            r"kaffee|tee",
            r"\b(?:tassen?|auf ein\w*|bei ein\w*|gratis|kostenlos\w*|leckere\w*|heisse\w*)\s+(?:\w+\s+)?$",
            r"^(?:\W+(?:und|oder)?\s*(?:tee|kuchen|snacks|kaltgetraenke\w*)){0,2}\W+(?:kostenlos|gratis|inklusive|kuchen)",
        ),
        # the imprint of every website
        (
            r"umsatzsteuer",
            r"\b(?:zuzueglich|zzgl\.?|inklusive|inkl\.?|einschliesslich|gesetzliche\w*)\s+(?:[\w%,.]+\s+){0,3}$",
            r"^\W*(?:id\w*|nr|nummer)\b",
        ),
        (r"absaetz\w*|absatz", r"\bnull\s+$", r"^\W*\d"),
        (
            r"auftragsverarbeitung",
            r"\b(?:vertrag\w*|abschluss\w*)\s+(?:\w+\s+){0,3}$",
            r"^.{0,60}\b(?:ab)?geschlossen",
        ),  # with the host of the website
        (r"netzwerk\w*", r"\bsozial\w*\s+$", r"(?!)"),
        (r"autokauf|kaufrecht", r"\bun-?$", r"(?!)"),  # what every shop excludes
        (
            r"(?:\w*video|\w*film)\w*",
            r"\b(?:einbett|eingebett|einbind|eingebunden)\w*\s+(?:\w+\s+){0,2}$",
            r"^\W+(?:\w+\W+){0,2}(?:einbett|eingebett)",
        ),
        (r"(?:betriebs)?fuehrung(?:en)?", r"(?!)", r"^\s+(?:von|eines|einer|des)\b"),  # "Führung von Konten"
        (r"kultur", r"(?!)", r"^,?\s+in der (?:wir|jede\w*|alle|man|menschen|sich)\b"),  # what a firm says about itself
        (r"bildung", r"(?!)", r"^\s+(?:von|eines|einer)\s+(?!kinder|jugend|menschen|frauen|maedchen)"),
        # what is free of charge here is not the thing itself
        (
            r"kostenlos\w*|kostenfrei\w*|gratis",
            r"\b(?:abonnier\w*|newsletter)\b[^.!?]{0,30}$",
            r"^(?:[ ,:-]+[\w-]+){0,3}?[ -]+"
            r"(?:\w*app|nummer|hotline|parkpl\w*|parken|wlan|w-lan|wifi|internet\w*|newsletter|\w*eintrag|download\w*|rueckruf\w*)\b",
        ),
        (r"sozial\w*", r"(?!)", r"^\W+(?:netzwerk\w*|medien|media|profile?|kanaele\w*|plattform\w*)\b"),
        (r"anonym", r"(?!)", r"^\W+(?:\w+\W+)?(?:statisti\w*|auswertung\w*|nutzung\w*|daten\w*)"),
        # what else is called like a boat, a trailer and a dive
        (r"boot\w*", r"\b(?:chelsea|desert|ankle|snow|winter|leder|biker|combat|cowboy|western|stiefel\w*)[\s-]+$", r"(?!)"),
        (
            r"(?:\w*-)?anhaenger\w*",
            r"(?:schluessel|kett\w*|schmuck|gold|silber|perlen|herz|taschen)[\s-]*(?:(?:mit|und|&|als)\s+)?$",
            r"^\w*kupplung",
        ),
        (r"tauch\w*", r"\b(?:ein|ab|unter)-?$", r"^\w*(?:\W+\w+){0,3}?\W+(?:ein|ab|auf)\b"),
        (r"kinesiologie", r"(?!)", r"^[\s-]*(?:tap|band|pflaster)"),
        (r"psychosomat\w*", r"(?!)", r"^\s+grundversorgung"),  # every family doctor has it
        (r"accessoires?", r"\bein\w*\s+(?:\w+\s+)?$", r"(?!)"),  # "mehr als nur ein Accessoire" says the jeweller
        (  # who buys a gun has to show it
            r"jagdschule|jagdschein",
            r"\b(?:auf|mit|ohne|gueltig\w*|ihr\w*|nur|gegen|eines)\s+(?:\w+\s+)?$",
            r"^\W*(?:inhaber|besitzer|vorlage|pflicht|erforderlich|noetig|/)",
        ),
        (r"ringen|ringerverein", r"\b(?:lange\w*|zaehe\w*|nach|mit|um|haende)\s+$", r"^\s+(?:um|mit|nach)\b"),
        # the kitchen of a restaurant is none to cook in
        (
            r"kueche",
            r"\b(?:warme\w?|unsere\w?|\w+isch\w*|\w*buergerlich\w*|regional\w*|saisonal\w*|international\w*|kreativ\w*|feine\w?|gehobene\w?|leichte\w?|"
            r"frische\w?|bodenstaendig\w*)\s+$",
            r"^\W+(?:von|ab|bis|taeglich|geoeffnet|geschlossen)\b|^\W*\d",
        ),
    )
]
_EQUIPPED = re.compile(
    r"\bherd|backofen|kuehlschrank|geschirrspuel|spuelmaschine|ausgestattet|zum kochen|mikrowelle|waschmaschine|schlafzimmer|benutz"
)
# since 2025 every website has a page about how well blind people can read it
_FOR_THE_BLIND = re.compile(
    r"^\W*(?:(?:information\w*|hinweis\w*|angaben) zur (?:digitalen )?)?barrierefreiheit\W*$|ueberpruefung der (?:digitalen )?barrierefreiheit|"
    r"rates barrierefrei|barrierefrei zugaenglich zu machen|inhalte (?:\w+ ){0,3}barrierefrei|"
    r"barrierefreiheits?-?\s?(?:erklaer|assist|tool|menue|einstell|modus|option|funktion|hinweis|widget|gesetz|staerk)|"
    r"erklaerung zur (?:digitalen )?barrierefreiheit|digitale\w* barrierefreiheit|"
    r"barrierefreie\w? (?:web|internet|pdf|dokument|version|text|video|film)|"
    r"barrierefreiheit (?:der|dieser|unserer) (?:web|internet|seite)"
)
_LANGUAGE = re.compile(
    r"(?:Türkisch|Arabisch|Ukrainisch|Russisch|Polnisch|Rumänisch|Bulgarisch|Kroatisch|Serbisch|Persisch|Englisch|Französisch|Spanisch|Italienisch|"
    r"Portugiesisch|Griechisch|Chinesisch|Vietnamesisch|Kurdisch|Ungarisch|Albanisch)"
)
# "in türkischer Sprache" and "türkische Spezialitäten", but not "türkische Geschäftspartner": the same word asks for a language or for a kitchen
_IN_THAT_LANGUAGE = re.compile(
    r"^(?:\W+\w+){0,5}?\W+\w*(?:sprach|kueche|spezialit|gericht|speise|restaurant|essen\b|weine?\b|feinkost|lebensmittel|delikatess|genuss|flair|ambiente)"
)
_FREE_OF = re.compile(r"(?:haustier|tier|hunde|katzen|auto)frei(?:e[nrsm]?)?")  # but "schmerzfrei" is what a cure for pain promises
# "Darf ich meinen Hund mitbringen?" is no yes. The line below says it.
_ASKED = re.compile(
    r"\W*(?:darf|duerfen|kann|koennen|ist|sind|gibt es|bietet|bieten|hat|habt|haben|wird|werden|nehmt|nehmen|verkauft|verkaufen|macht|machen|"
    r"akzeptiert|is|are|can|may|do|does)\b.*\?\W*$"
)
# "Haben Sie Schimmel in der Wohnung?" is an offer in disguise
_ABOUT_YOU = re.compile(r"\W*(?:ist|sind|hat|habt|haben|wird|werden|kann|koennen)\s+(?:ihr\w*|dein\w*|eu(?:er|re)\w*|sie|du)\b")
_YES = re.compile(r"\W*(?:ja\b|gerne?\b|natuerlich|selbstverstaendlich|klar\b|na klar|sehr gerne?|yes\b|sure\b|of course)")
_NO = re.compile(
    r"^\W*(?:klares )?(?:nein|leider|nicht(?! nur)|no)\b|"
    r"\b(?:leider (?:nicht|kein\w*)|nicht (?:erlaubt|gestattet|moeglich|geeignet)|kein\w*(?! problem))\b"
)
# what every website or a spoiled one says, whatever it is about: credits of pictures, tools for the blind, gambling
_NO_CONTENT = re.compile(
    r"cookie|inhalte entsperren|service akzeptieren|personenbezogen|data.mining|ausdruecklich vorbehalten|"
    r"datenschutzerkl|nachfolgend gemeinsam|epilep|blitze und reduz|startguthaben|casino|sportwett|spielautomat|freispiel|\bspins\b|cashback|"
    r"identitaet dieser natuerlich|physiologischen, genetisch|"
    r"\bphotos? by\b|low angle|stock.?foto|lizenzfrei|stock\.adobe|shutterstock|unsplash|pixabay|istock|freepik|pexels"
)
_OWN_NAMES = re.compile(  # languages as they call themselves: that is how the menu of a website looks, not a list of what somebody speaks
    r"\b(?:deutsch|english|espanol|español|francais|français|italiano|portugues|português|polski|turkce|tuerkce|nederlands|romana|română|cestina|čeština|"
    r"magyar|hrvatski|srpski|dansk|svenska|norsk|suomi|български|русскии|русский|українська|ελληνικα|ελληνικά|shqip)\b|فارسی|العربية|中文|日本語|한국어|עברית|ไทย|हिन्दी"
)
_SPOKEN = re.compile(r"sprech|spricht|gesprochen|sprachkenntnis|muttersprach|spoken|speak")
# 'Geigen' says enough for 'Geigenunterricht', but 'Wimpern' not for 'Wimpernverlaengerung'
_EMPTY_END = set(
    """unterricht kurs kurse kursus stunde stunden lehrer lehrerin trainer reparatur reparaturen werkstatt werkstaetten verlag verlage laden laeden
    shop shops geschaeft geschaefte fachgeschaeft haendler handel boutique markt bar bars cafe cafes restaurant restaurants lokal lokale fotograf
    fotografen fotografin pension praxis arzt aerzte aerztin behandlung schule schulen studio studios verein club firma firmen""".split()
)
# too much stands under these beginnings: they need any word about teaching behind them
_WIDE_START = {
    "schwimm", "tanz", "musik", "fahr", "reit", "sprach", "koch", "sport", "mal", "kunst", "hunde", "kinder", "computer", "yoga", "tennis", "schreib",
}  # fmt: skip
_TEACHING = (
    r"\w*(?:[\s-]*(?:kurs|unterricht|stunde|lehr|schul|training|coach|ausbild|scheine?\b|pruefung)|"
    r"[\s-]+(?:(?:fahren|laufen|spielen)\s+)?(?:er)?lern)"  # and not "bei unseren Künstlern"
)
# the first half of these says nothing alone: "Online-Buchung" is no online course and "jeden Abend" no evening class
_EMPTY_START = set(
    """abend morgen wochenend ferien einzel gruppen eltern kinder senioren firmen online probe schnell intensiv kompakt grund gesamt hoch haupt real
    berufs volks foerder integration regional umwelt ruecken roll laden leih work gross super fach meister privat haus tier akutsprech naeh foto
    ruder toepfer schnupper gesicht wurzel selbsthilfe praevention floh kletter videosprech mieter dorf allgemein augen alten bauern bereitschaft
    betriebs durchgang euro ein-euro 1-euro frauen maenner jugend garten geschicht haut herz internet land lauf miet heimat ringer nacht notdienst
    notfall presse sonnen strand voll welt eine-welt wochen zeichen head grow copy handy techno""".split()
)
_TEACH_END = set("unterricht kurs kurse kursus stunde stunden lehrer lehrerin trainer schule schulen studio studios".split())
_RENTAL = re.compile(r"(?:verleih|vermiet|(?:aus)?leih(?:en|e)$|miet(?:en|e)$)")  # "Anhängerverleih", "Boot mieten"
# their vowel stays as it is: "Kuchen" is baked in a "Küche", and "Gründer" stand in no "Grundbuch"
_STIFF = set("kuch kuech ford hort druck fug fugen kraeut toepf naeh kuerz anfaeng gruend queer grund strom".split())
_SMALL = set("wir mit ohne nur vor zum zur aus von fuer in im am an auf bei".split())  # "mit Fahrer" is not "wir fahren mit"
_OPEN = 5  # shorter stems have to stand at the start of a word, or "Hot" would be found in every hotel


@lru_cache(maxsize=1)
def _groups() -> list[tuple[list[str], list[str]]]:
    """(the words somebody may ask for, the words that answer it)"""
    lines = (Path(__file__).parent / "same.txt").read_text(encoding="utf-8").splitlines()
    halves = [[[w.strip() for w in half.split(",") if w.strip()] for half in line.split(" > ")] for line in lines if line.strip() and line[0] != "#"]
    return [(h[0], [w for half in h for w in half]) for h in halves]


def stem(word: str) -> str:
    """'persisches' -> 'persisch', 'Reptilien' -> 'reptili'. Short words stay whole."""
    low = fold(word)
    return _END.sub("", low) if len(low) > 5 else low


_VOWEL = re.compile(r"aeu|au|ae|oe|ue|a|o|u")
_BENT = {"aeu": "ae?u", "au": "ae?u", "ae": "ae?", "a": "ae?", "oe": "oe?", "o": "oe?", "ue": "ue?", "u": "ue?"}


def _either(root: str) -> str:
    """'buch' finds 'buecher' and 'baeum' finds 'baum': the last vowel may change."""
    if root in _STIFF:
        return re.escape(root)
    last = next(reversed(list(_VOWEL.finditer(root))), None)
    return f"{re.escape(root[: last.start()])}{_BENT[last[0]]}{re.escape(root[last.end() :])}" if last else re.escape(root)


def _between(part: str, itself: bool) -> str:
    """What may stand behind one part of a phrase: the end of the word, a hyphen or a space. Behind a small word nothing but the space."""
    if itself:
        return r"[\s-]*"
    if len(part) < 3 or part in _SMALL:
        return r"(?!\w)[\s-]*"
    return r"['’]?[\s-]*" if len(part) == 3 else r"\w*['’]?[\s-]*"


def _pattern(word: str) -> str:
    """One word or a phrase of one group as it can stand in a folded text."""
    if word.startswith("="):
        return rf"(?<![\w]){re.escape(fold(word[1:]))}(?![\w])"
    parts_of = [w for w in re.split(r"[\s'’-]+", word) if w]
    itself = len(parts_of) > 1 and parts_of[0] in ("selbst", "selber")  # a sauce that is "selbstgemacht" is nothing to make oneself
    parts = [w if itself and not n else stem(w) for n, w in enumerate(parts_of)]
    if len(parts) > 1:  # "Girls' Day", but "Vorwort" is not "vor Ort"
        behind = [_between(p, itself) for p in parts_of[:-1]] + [r"(?!\w)" if len(parts[-1]) < 3 else ""]
        return r"(?<!\w)" + "".join(_either(p) + b for p, b in zip(parts, behind, strict=True))
    root = parts[0]
    if not re.search(r"[a-z]", root):  # another script
        return re.escape(root)
    if len(root) > _OPEN:
        return _either(root)
    whole = fold(parts_of[0])
    if len(whole) > _OPEN:  # "Reifen": Reifen, Winterreifen and Reifendienst, but not "reift"; "Locken" and not "lockeres"
        bent = rf"(?<!\w){_either(root)}(?:e[nrs]?|s|n)?(?!\w)"
        return rf"{bent}|(?<!\w){re.escape(whole)}|(?<=\w\w\w){re.escape(whole)}(?!\w)"
    after = r"(?!script|e?rt|stra(?:ss|\.))" if len(root) >= 4 else r"(?:e|en|er|es|s)?(?!\w)"  # no Java in JavaScript, no Hund in hundert
    return rf"(?<!\w){_either(root)}{after}"


def _to_rent(thing: str) -> list[str]:
    """Whoever lends boats writes "Bootsverleih", "Boote mieten", "Mietboote" or "Vermietung von Booten"."""
    it = rf"{_either(re.sub(r'(?<=...)(?:e[nrs]?|n|s)$', '', thing))}(?:e|en|er|ern|n|s|es|se|sen)?"
    return [
        rf"{it}(?:-?|[ -]+)(?:zu )?(?:ver|aus)?(?:miet|leih)\w*",
        rf"{it}[ ,/&]+(?:[\w-]+[ ,/&]+){{1,2}}?(?:zu )?(?:ver|aus)?(?:mieten|leihen)\b",  # "Boote und Kajaks mieten"
        rf"{it}-(?: ?[,/]| (?:und|oder|&)) (?:[\w-]+[ ,/&]+){{0,3}}?\w*(?:verleih|vermiet)",  # "Ski- und Snowboardverleih"
        rf"(?<!\w)(?:miet|leih)-?{it}(?!\w)",
        rf"(?:verleih\w*|vermiet\w*|ausleih\w*|mietpark|mietstation)\W+(?:[\w-]+\W+){{0,4}}?\w*{it}(?!\w)",
    ]


def _of_the_kind(name: str) -> list[str]:
    """The name of a kind of places is met by the words people ask for it with: a 'Wintergartenbauer' by 'Wintergärten', a 'Schadstoffsanierung'
    by 'Asbestsanierung'. But 'Baumaschinen' alone rents nothing out."""
    kind = EXACT.get(name)
    if not kind:
        return []
    rents = _RENTAL.search(name)
    words = [re.escape(w) for w in kind.telling if not rents or re.search(r"verleih|vermiet|^miet", w)]
    return [rf"(?<!\w)(?:{'|'.join(words)})\w*"] if words else []  # as it is written there: a "Zimmerer" is found in no "Wohnzimmer"


def _bare(phrase: str) -> list[str]:
    """'mit separatem Raum' and 'separater Raum' are the same wish."""
    return [stem(w) for w in fold(phrase).split() if w not in ("mit", "ein", "eine", "einem", "einer")]


_SPECIALIST = re.compile(r"fachanw(?:alt|aelt\w*) fuer (\w+)recht")


@lru_cache(maxsize=2000)
def ways(wish: str) -> re.Pattern:
    """Every way to say it, as one pattern."""
    if m := _SPECIALIST.fullmatch(fold(wish)):  # "Fachanwältin für Arbeits- und Sozialrecht" is one for both
        return re.compile(rf"fachanw(?:a|ae)lt\w*[^.!?|\n]{{0,70}}?\b{re.escape(m[1])}(?:recht|-(?=\s*(?:,|und|&|sowie|u\.)))")
    wide = [w[1:] for w in _said(wish) if w[0] == "~"]
    return re.compile("|".join(dict.fromkeys([*(_pattern(w) for w in _said(wish) if w[0] != "~"), *wide])))


@lru_cache(maxsize=2000)
def _said(wish: str) -> tuple[str, ...]:
    """The word itself, the first half of a compound, and the words of its group. ~ before a pattern that is ready."""
    from reachpilot.named import BRANDS, split_compound

    low = fold(wish).strip()
    said, wide = [f"={low}" if low in BRANDS else low], []  # a "Ford" is no "Förderung", a "Mini" no "Minijob"
    if " " not in low:
        first, end = split_compound(low)
        if _RENTAL.match(end) and len(first) > 2:
            wide = _to_rent(first)
        elif end in ("schule", "schulen") and len(first) > 2 and first not in _EMPTY_START:  # a shop for divers is no school for them
            wide = [rf"(?<!\w){_either(first)}{_TEACHING}"]
        elif first in _WIDE_START and end in _TEACH_END:
            wide = [rf"(?<!\w){re.escape(first)}{_TEACHING}"]
        elif end in _EMPTY_END and len(first) >= 4 and first not in _EMPTY_START | _WIDE_START:
            said.append(first)
    elif len(words := low.split()) == 2 and _RENTAL.match(words[1]):
        wide = _to_rent(words[0])
    wide += _of_the_kind(low)
    own = {stem(w.lstrip("=")) for w in said}
    for wishes, group in _groups():
        if any(stem(w.lstrip("=-")) in own for w in wishes):
            said = [w for w in [*said, *group] if f"={w}" not in group and f"-{w}" not in group]  # "=hund": and not "hundert"
    if " " in low:
        words = [w for w in low.split() if len(w) > 2]
        same = [g for wishes, g in _groups() if any(_bare(x) == _bare(low) for x in wishes)]
        said += [w for g in same for w in g if f"={w}" not in g and f"-{w}" not in g]
        if len(words) == 2 and words[0] not in _SMALL:  # "Was auf den Teller kommt, suchen wir selbst aus"
            said.append(f"{words[1]} {words[0]}")
    said = [w for w in said if w[0] != "-" and f"-{w}" not in said]
    return tuple(dict.fromkeys([*said, *(f"~{w}" for w in wide)]))


@lru_cache(maxsize=1)
def _unlike() -> tuple[re.Pattern, dict[str, tuple[str, ...]]]:
    """(longer pieces that mean something else, what they are mistaken for). A whole word starts with =."""
    lines = (Path(__file__).parent / "unlike.txt").read_text(encoding="utf-8").splitlines()
    looked_for: dict[str, tuple[str, ...]] = {}
    for line in lines:
        if line.strip() and line[0] != "#":
            for_what = tuple(w.strip() for w in line.partition(":")[0].split(","))
            for piece in filter(None, (w.strip() for w in line.partition(":")[2].split(","))):
                looked_for[piece] = looked_for.get(piece, ()) + for_what
    pieces = sorted((w for w in looked_for if w[0] != "="), key=len, reverse=True)
    return re.compile(rf"(?=({'|'.join(map(re.escape, pieces))}))"), looked_for


def _other(word: str, start: int, hit: str, wish: str) -> bool:
    """Whether a longer piece of the word is meant than the one that was looked for. start: where the hit begins in the word. A 'Fahrstuhl' is no
    'Stuhl', but it was looked for itself if somebody wants an 'Aufzug'."""
    low, (pieces, looked_for) = fold(wish), _unlike()
    if "kindergarten" in word and low.startswith(("kita", "kindertag")):  # no garden, but what is asked for
        return False
    if "_" in word:  # "keyboard_arrow_down" is the name of an icon
        return True

    def mistaken(piece: str) -> bool:
        return any(x in hit or (len(hit) > 3 and hit in x) for x in looked_for[piece])

    said = [w.lstrip("=") for w in _said(wish)]
    if f"={word}" in looked_for and word not in said and mistaken(f"={word}"):
        return True
    end = start + len(hit)
    longer = (m for m in pieces.finditer(word) if m.start() < end and start < m.end(1) and (m.start() < start or m.end(1) > end))
    return any(mistaken(m[1]) and not any(m[1] in w for w in said) for m in longer)


def _in_a_menu(whole: str, at: int) -> bool:
    around = whole[max(0, at - 160) : at + 160]
    return len(set(_OWN_NAMES.findall(around))) > 3 and not _SPOKEN.search(around)


def _answer(lines: list[str], number: int) -> str:
    """What stands below a question, unless it is the next question."""
    below = next((x.strip() for x in lines[number + 1 : number + 4] if x.strip()), "")
    return "" if below.endswith("?") else below


def _says_no(answer: str) -> bool:
    low = fold(answer)[:90]
    return bool(_NO.search(low)) and not _YES.match(low)


def forbidden(wish: str, text: str) -> str:
    """'Hunde sind auf unserem Gelände nicht zugelassen' is an answer too, and so is 'haustierfrei' or a no to the question."""
    pattern, (whole, lines, folded) = ways(wish), _page(text)
    if not pattern.search(whole):
        return ""
    for number, (line, low) in enumerate(zip(lines, folded, strict=True)):
        for m in pattern.finditer(low):
            word = re.match(r"\w*", low[m.start() :])[0]
            if _FORBIDDEN.search(low[m.end() :]) or (_FREE_OF.fullmatch(word) and "frei" not in fold(wish)):
                return line.strip()[:200]
            if _ASKED.fullmatch(low) and (said := _answer(lines, number)) and _says_no(said):
                return f"{line.strip()} {said}"[:200]
    return ""


def is_negated(sentence: str, stem: str) -> bool:
    """'müssen nicht auf Salsa verzichten', 'Hunde bitte nicht': close to a no, a word proves nothing. stem: a pattern on the folded sentence."""
    no = r"\b(?:nicht(?! nur)|kein\w*|verboten|untersagt|leider|weder)\b"
    return bool(re.search(rf"{no}(?:\W+\w+){{0,3}}?\W+(?:{stem})|(?:{stem})\w*(?:\W+\w+){{0,5}}?\W+{no}", sentence))


@dataclass(frozen=True)
class Found:
    """A word in a line. line, own and behind (the next words) as they are written, before and after as folded text."""

    line: str
    before: str
    begun: str  # the first half of the word, if the match starts inside it
    hit: str
    word: str
    after: str
    own: str
    behind: str


_OF_A_MINISTRY = re.compile(r"ministeri\w*\s+(?:fuer|des)\b[^.;:|]{0,90}$")  # "gefördert vom Bundesministerium für Bildung und Forschung"


def _means_something_else(wish: str, x: Found) -> bool:
    """The letters are there, but not the thing."""
    if _NOT.search(x.before[-60:]) or _NOT_AFTER.search(x.after[:70]) or _other(x.word, len(x.begun), x.hit, wish) or _BEFORE.fullmatch(x.begun):
        return True
    low = fold(wish)
    if low == "it" and not x.own.startswith("IT"):  # "It's all about visibility"
        return True
    if "frei" not in low and _FREE_OF.fullmatch(x.word):  # "eine haustierfreie Wohnung"
        return True
    if re.search(r"\bhttps?://[^\s\"<>]*$", x.before):  # "https://zeitung.example/laden-in-der-altstadt" is an address
        return True
    if _NO_CONTENT.search(f"{x.before[-90:]}{x.word}{x.after[:60]}") and not _NO_CONTENT.search(low) or re.match(r"[\w.+-]*@", x.after):
        return True  # "medien@beispiel.de" says nothing about media
    if low in _ALSO_VERBS and x.word.startswith(low[:4]) and x.own[:1].islower() and x.line != x.line.lower():
        return True
    if x.word == "baden" and re.match(r"[\s-]+(?:wue?rt|baden\b)", x.after):  # "Baden-Württemberg"
        return True
    if low == "bad" and x.word == "bad" and (spa := re.match(r"[\s-]+(\w+)", x.after)) and spa[1] in _spas():  # "Bad Vilbel"
        return True
    if any(about.fullmatch(low) and (before.search(x.before) or behind.search(x.after)) for about, before, behind in _ASIDE):
        return low != "kueche" or not _EQUIPPED.search(fold(x.line))
    if low.startswith("barrierefrei") and _FOR_THE_BLIND.search(fold(x.line)):
        return True
    if _LANGUAGE.fullmatch(wish) and x.own[:1].islower() and x.word != low and x.word.startswith(low) and "sprach" not in x.word:
        if not x.before.endswith("-") and not _IN_THAT_LANGUAGE.search(x.after):
            return True
    if not _OF_A_HOUSE.fullmatch(low):
        return False
    return bool(_ELSEWHERE.search(x.after) or _IN_A_TOWN.search(x.behind) or _PAST_IT.search(x.before) or _PUBLIC.search(x.line))


@lru_cache(maxsize=1)
def _spas() -> frozenset[str]:
    """What stands behind 'Bad' in the name of a town or a part of one."""
    from reachpilot.geo import _codes

    return frozenset({re.split(r"\W", name[4:])[0] for name in _codes()[1] if name.startswith("bad ")} | {"cannstatt", "godesberg", "boll"})


def _is_the_castle(word: str, before: str, its_name: bool) -> bool:
    if _CASTLE_ITSELF.search(word):
        return True
    if re.search(r"\b(?:zu[mr]?|vom|des|am|beim|nahe)\s+(?:\w+er\s+)?$", before):  # "Gasthaus zur Burg"
        return False
    return bool(_WITHIN.search(before)) or (its_name and not _NEARBY.search(before[-45:]))


@lru_cache(maxsize=200)
def _page(text: str) -> tuple[str, list[str], list[str]]:
    """A page as folded text, its lines, and the lines folded. One page is asked for many words, and nothing takes longer than folding it."""
    lines = text.splitlines()
    folded = [fold(line) for line in lines]
    return "\n".join(folded), lines, folded


@lru_cache(maxsize=4000)
def _mentions(wish: str, text: str) -> bool:
    """Asked several times of the same page: when it is sorted, when the pages behind it are looked for, and when the match is checked."""
    return bool(ways(wish).search(_page(text)[0]))


def told(wish: str, text: str) -> str:
    """The words around the place where a text says it, or nothing. 'Kein Brunch' does not count. The first two lines name the place itself."""
    return next(_all_told(wish, text), "")


def how_often(wish: str, text: str, most: int = 5) -> int:
    """How many times a text says it: a museum about railways says it more than once."""
    return sum(1 for _ in islice(_all_told(wish, text), most))


def _all_told(wish: str, text: str) -> Iterator[str]:
    if " oder " in wish:  # "Türkisch oder Arabisch": one of them is enough
        for part in wish.split(" oder "):
            yield from _all_told(part, text)
        return
    if not _mentions(wish, text):  # most pages do not say it at all
        return
    pattern, (whole, lines, folded), passed = ways(wish), _page(text), 0
    castle = bool(_CASTLE.fullmatch(fold(wish)))
    for number, (line, low) in enumerate(zip(lines, folded, strict=True)):
        at, words, more = passed, line.split(), ""
        passed += len(low) + 1
        if line.startswith("### http"):  # the address of a page is no sentence on it
            continue
        if "?" in low and _ASKED.fullmatch(low) and pattern.search(low):
            more = _answer(lines, number)
            if _says_no(more) or not (more or _ABOUT_YOU.match(low)):
                continue
        for m in pattern.finditer(low):
            before, rest = low[: m.start()], low[m.end() :]
            begun, ended = re.search(r"\w*$", before)[0], re.match(r"\w*", rest)[0]
            first = len(before.split())
            at_word = first - 1 if before and not before[-1].isspace() else first  # "Stuttgart-Bad Cannstatt" is two words, and this is in the first
            own = words[at_word].lstrip("\"'„“»«‚(-–•*#/") if at_word < len(words) else ""
            found = Found(line, before, begun, m[0], begun + m[0] + ended, rest[len(ended) :], own, " ".join(words[at_word + 1 : at_word + 4]))
            if _means_something_else(wish, found) or (castle and not _is_the_castle(found.word, before, number < 2)):
                continue
            if number > 1 and _OF_A_MINISTRY.search(before):
                continue
            if _OWN_NAMES.fullmatch(found.word) and _in_a_menu(whole, at + m.start()):
                continue
            start = max(0, first - 7)
            source = ["Laut Karte: …"] if start and line.startswith("Laut Karte: ") else []
            quote = " ".join([*source, *words[start : first + 8], *more.split()[:9]]).strip(" -•·|,;:")
            yield quote if len(quote) <= 160 else quote[:157].rsplit(" ", 1)[0] + " …"
