"""Who needs what after winning a public contract. A customer of ours sells something; this table says which winners can use it.

Every entry has codes of the EU procurement vocabulary (CPV) and words. A precise code is enough. Many notices carry only a general one, such
as 45000000 for any building work: then the title has to name the work. Checked by eye on samples of 17,681 real awards, see docs/eval.md."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

from reachpilot.embed import fold

GENERAL = {"45000000", "45200000", "45210000", "45100000", "45110000", "45400000", "45300000", "45262700", "45220000", "45260000"}
_SHELL = r"rohbau|baumeister|maurer|mauerwerk|beton(?:bau|arbeit)|stahlbeton|hochbau|erweiterter rohbau"
_EARTH = r"erdarbeit|erdbau|tiefbau|kanalbau|strassenbau|gehweg|radweg|leitungsbau|spezialtiefbau|verbau|gleisbau|brueckenbau|deichbau|aushub"
_SKIN = r"dach(?:deck|abdicht|sanier|arbeit|klempner)|fassade|wdvs|aussenputz|klinker|gerueststellung"
_WRECK = r"abbruch|rueckbau|entkern|schadstoffsanier|asbest"
_INSIDE = r"trockenbau|innenputz|putzarbeit|estrich|fliesen|bodenbelag|bodenbelaege|maler|parkett|tischler|schreiner|innentuer"
_POWER = r"elektro|starkstrom|schwachstrom|photovoltaik|pv-anlage|beleuchtung|blitzschutz|brandmelde|fernmelde"
_PIPES = r"sanitaer|heizung|lueftung|kaelte|raumluft|\bhls\b|\brlt\b|waermepumpe|klempner"
_NO_SHELL = "452621 452624 4526267 4526268 45112713 45232460"  # scaffolding, steel stairs, railings, welding, green roofs, plumbing
_BUILDING = "|".join(
    (_SHELL, _EARTH, _SKIN, _WRECK, _INSIDE, _POWER, _PIPES, r"zimmerer|holzbau|metallbau|schlosser|stahlbau|fenster|landschaftsbau")
)


@dataclass(frozen=True)
class Supply:
    id: str
    name: str  # what the customer of ours sells
    why: str  # one sentence for the letter and the report
    codes: str = ""
    words: str = ""
    without: str = ""  # these titles only sound like it
    never: str = ""  # codes inside the wide ones above that mean something else: scaffolding and railings are filed next to concrete
    least: float = 0  # euros; for offers that make sense from a certain size
    said: str = ""  # how sellers name it: "Wir vermieten Bagger"

    @cached_property
    def _codes(self) -> tuple[str, ...]:
        return tuple(self.codes.split())

    def fits(self, title: str, cpv: str, value: float = 0) -> bool:
        if value < self.least or (self.never and cpv.startswith(tuple(self.never.split()))):
            return False
        low = fold(title)
        if self.without and re.search(self.without, low):
            return False
        precise = cpv not in GENERAL and cpv.startswith(self._codes) if self._codes else False
        return precise or bool(self.words and cpv[:2] == self.codes[:2] and re.search(self.words, low))


SUPPLIES = [
    Supply("maschinen", "Baumaschinen und Geräte mieten", "Für Erdarbeiten, Rohbau und Abbruch werden Maschinen auf Zeit gebraucht.",
           "45111 45112 45113 45231 45232 45233 45234 45221 45247 45262", f"{_SHELL}|{_EARTH}|{_WRECK}",
           r"estrich|korrosion|kampfmittel|werkstein|geruest|pflanzung", _NO_SHELL,
           said=r"bagger|baumaschin|radlader|ruettelplatte|minibagger|baugeraet"),
    Supply("geruest", "Gerüste stellen", "Arbeiten an Dach, Fassade und Rohbau brauchen ein Gerüst.",
           "45261 45443 45321 452625 452623",
           f"{_SHELL}|{_SKIN}|zimmerer|holzbau|fensterarbeit", r"innendaemm|bodenplatte|werkstein|estrich|fernwaerme|isolierleist",
           said=r"geruest"),
    Supply("krane", "Krane und Hebetechnik", "Beim Rohbau, Stahlbau und Holzbau müssen schwere Teile gehoben werden.",
           "45223 45261 452623 45221",
           f"{_SHELL}|stahlbau|holzbau|fertigteil|dachtragwerk|modulbau|raummodul|brueckenbau", r"estrich|korrosion|werkstein",
           said=r"\bkran|\bkraene|hebetechnik|arbeitsbuehne"),
    Supply("entsorgung", "Container und Entsorgung", "Bei Abbruch, Erdarbeiten und Sanierung fällt viel Material an, das weg muss.",
           "45111 45112 45262 45421141 45421152", f"{_WRECK}|{_EARTH}|{_SHELL}|trockenbau|dachsanier|dachdeck",
           r"estrich|korrosion|geruest", _NO_SHELL,
           said=r"container|entsorg|bauschutt"),
    Supply("baustoffe", "Baustoffe liefern", "Für den Auftrag wird Material gebraucht, oft in kurzer Zeit.",
           "4526 4541 4543 4544 45421 45223 4523 45113", f"{_SHELL}|{_EARTH}|{_SKIN}|{_INSIDE}",
           said=r"baustoff|zement|daemmstoff|ziegel"),
    Supply("elektro", "Elektromaterial liefern", "Für den Auftrag werden Kabel, Schalter und Leuchten gebraucht.",
           "4531 45317", _POWER, r"aufzug", "45313",
           said=r"elektromaterial|kabel|leuchten"),
    Supply("shk", "Sanitär-, Heizungs- und Lüftungstechnik liefern", "Für den Auftrag wird Haustechnik gebraucht.",
           "4533", _PIPES,
           said=r"sanitaerartikel|heizkoerper|waermepumpen liefern"),
    Supply("personal", "Fachkräfte für Elektro, Haustechnik und Maler", "Mit einem neuen Auftrag fehlen oft Leute.",
           "4531 4533 45442 50711 50720", f"{_POWER}|{_PIPES}|maler",
           r"aufzug|dach|putz|trockenbau|rohbau|tiefbau|estrich|kueche", "45313"),  # agency workers are banned from the building trade itself
    Supply("software-bau", "Software für Handwerk und Bau", "Mit dem Auftrag wachsen Planung, Zeiterfassung und Aufmaß.",
           "45", _BUILDING,
           said=r"bausoftware|handwerkersoftware|aufmass|baustellen-?app|zeiterfassung"),
    Supply("software-planung", "Software für Planer", "Ein neuer Planungsauftrag braucht Termine, Pläne und Abrechnung.",
           "712 713 715",
           said=r"\bcad\b|\bbim\b|planungssoftware"),
    Supply("arbeitsschutz", "Arbeitskleidung und Arbeitsschutz", "Auf der Baustelle ist Schutzausrüstung Pflicht.",
           "45", _BUILDING,
           said=r"arbeitsschutz|arbeitskleidung|berufsbekleidung|sicherheitsschuh|schutzausruest"),
    Supply("fahrzeuge", "Transporter und Fuhrpark", "Mehr Aufträge heißt mehr Fahrten.",
           "45 909 906 601 773 797 641 772", _BUILDING,
           said=r"transporter|fuhrpark|nutzfahrzeug|firmenwagen"),
    Supply("buergschaft", "Bürgschaften und Bauversicherung", "Öffentliche Auftraggeber verlangen bei Bauaufträgen oft eine Sicherheit.",
           "45", _BUILDING, least=250_000,
           said=r"buergschaft|bauversicherung|kaution"),
    Supply("finanzierung", "Finanzierung und Factoring", "Material und Löhne sind zu zahlen, lange bevor der Auftraggeber zahlt.",
           "45 909 601 72 713 797", _BUILDING, least=250_000,
           said=r"factoring|vorfinanz|betriebsmittelkredit"),
    Supply("trocknung", "Bautrocknung und Heizgeräte", "Putz und Estrich müssen trocknen, im Winter braucht das Wärme.",
           "45410 45432 45262", r"estrich|putzarbeit|innenputz|rohbau|trockenbau", never=f"{_NO_SHELL} 452622",
           said=r"bautrockn|heizgeraet"),
    Supply("baureinigung", "Baureinigung", "Vor der Übergabe muss der Bau sauber sein.",
           "45421 4543 45442 45410 4521", f"{_INSIDE}|schluesselfertig|generalunternehm",
           r"dach|tiefbau|aussenanlage|rohbau|erdarbeit|bruecke|strasse|lueftung|elektro|sanitaer|heizung|kaelte|geruest|abbruch",
           said=r"baureinigung|bauendreinigung"),
    Supply("bewachung", "Baustellen bewachen und absichern", "Auf großen Baustellen verschwinden Kabel, Werkzeug und Maschinen.",
           "45213 45214 45212 4531 45221 45233 45234", f"{_SHELL}|{_EARTH}|elektro|schluesselfertig|generalunternehm", least=500_000,
           said=r"baustellenbewach|wachdienst|videoueberwach"),
    Supply("vermessung", "Vermessung und Drohnen", "Vor und während der Arbeiten muss vermessen werden.",
           "45111 45112 45231 45232 45233 45234 45221 45247",
           f"{_EARTH}|{_SHELL}", r"beschichtung|entkern", f"{_NO_SHELL} 451111 45233228",
           said=r"vermess|drohne"),
    Supply("pflanzen", "Pflanzen, Erde und Garten", "Für Außenanlagen und Pflanzungen wird Ware gebraucht.",
           "451127 773 03452",
           r"landschaftsbau|aussenanlage|freianlage|pflanz|gruenanlage|gruenflaeche|baumpflege|spielplatz", r"kanal|abwasser",
           said=r"pflanzen|baumschul|rollrasen|saatgut"),
    Supply("statik", "Statik und Fachplanung", "Architekten mit einem neuen Auftrag brauchen Fachleute für Statik und Technik.",
           "712", r"objektplanung|architekt|generalplan|gebaeudeplanung",
           r"fachplanung|technische ausruestung|elektro|geothermie|\bhls\b|\belt\b|projektsteuer|ueberwachung|verkehrsanlage|klaeranlage|freianlage",
           said=r"statik|tragwerksplan"),
    Supply("it", "Entwickler und IT-Partner", "IT-Aufträge brauchen oft zusätzliche Leute oder Technik.",
           "720 722 723 724 725 726 480 482 484 488 489 727",
           without=r"lizenz|subs[ck]ription|wartungsverlaenger|softwarewartung|softwarepflege|hardware|enterprise agreement", never="4882"),
    Supply("reinigungsbedarf", "Reinigungsmittel und Maschinen", "Ein neues Objekt braucht Ausstattung vom ersten Tag an.",
           "9091 90921 9061", without=r"winterdienst|oelspur|abfall|entsorgung|schaedling|ratten",
           said=r"reinigungsmittel|reinigungsmaschin|putzmittel"),
    Supply("personal-dienst", "Personal für Reinigung, Logistik und Sicherheit", "Neue Objekte und Touren brauchen sofort Leute.",
           "909 906 601 797 641 634", without=r"schaedling|ratten"),
    Supply("telematik", "Tourenplanung und Telematik", "Neue Touren wollen geplant und nachgewiesen werden.",
           "601 905 906 641 909",
           said=r"telematik|tourenplan|gps-?ortung"),
    Supply("lebensmittel", "Lebensmittel und Küchenbedarf", "Kantinen und Schulessen brauchen jeden Tag Ware.",
           "555 553 551", r"verpflegung|mittagessen|catering|kantine",
           said=r"lebensmittel|grosskueche|kuechenbedarf"),
]  # fmt: skip
BY_ID = {s.id: s for s in SUPPLIES}


def sold(text: str) -> str:
    """'Wir vermieten Bagger' -> 'maschinen'. Empty if nobody knows which contracts need it."""
    low = fold(text)
    return next((s.id for s in SUPPLIES if s.said and re.search(s.said, low)), "")


def fitting(supply: str) -> Callable:
    """A question for rows of the award archive."""
    s = BY_ID[supply]
    return lambda row: s.fits(row["title"], row["cpv"], row["value"] or 0)
