"""Turn the user's free-text description into a structured target profile."""

import logging
import re

from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from reachpilot.concepts import Concept, get, usual_places
from reachpilot.embed import fold
from reachpilot.food import diets_in, narrowed
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import MODES

READING = 2  # raised when requests are understood so differently that old searches should be read again


class TargetProfile(BaseModel):
    mode: str = "sales"
    offer_summary: str = Field(description="One sentence: what the user offers or asks for.")
    keywords: list[str] = Field(
        default_factory=list, description="Topics and skills from the description to search for, 1-2 words each, most important first."
    )
    industries: list[str] = Field(
        default_factory=list, description="Kinds of organisations to contact, e.g. 'Restaurant', 'Hotel', 'Software'. Never the user's own product."
    )
    regions: list[str] = Field(default_factory=list, description="Cities or regions, e.g. 'Frankfurt am Main'.")
    radius_km: int = 50
    company_size: str | None = Field(default=None, description="e.g. '10-200 Mitarbeitende' or null")
    roles_to_address: list[str] = Field(default_factory=list, description="Who to address, e.g. 'Inhaber'.")
    job_titles: list[str] = Field(
        default_factory=list,
        description="Only for job applications: 2 to 4 short search phrases for the wanted field, e.g. 'Datenanalyse', 'Softwareentwicklung'.",
    )
    exclusions: list[str] = Field(default_factory=list, description="Single words for what the user does not want: 'kein Vertrieb' gives 'Vertrieb'.")
    employment_type: str = Field(default="", description="Only for job applications, e.g. Werkstudent, Praktikum, Vollzeit, Teilzeit.")
    remote_ok: bool = Field(default=False, description="Only for job applications: true if the description accepts remote work.")
    must_have: list[str] = Field(
        default_factory=list,
        description="Requirements the user stated ('muss', 'ohne', 'maximal', ...), one per entry, in German, close to the user's words.",
    )
    nice_to_have: list[str] = Field(default_factory=list, description="Wishes that are not strictly required.")
    details: str = Field(default="", description="Leave empty.")
    max_results: int = Field(default=40, description="Leave at 40.")
    max_drafts: int = Field(default=30, description="Leave at 30.")
    concept: str = Field(default="", description="Leave empty.")
    use_documents: bool = Field(default=True, description="Leave true.")
    thorough: SkipJsonSchema[bool] = False  # the language model reads every match itself: minutes instead of seconds
    sources: SkipJsonSchema[list[str]] = Field(default_factory=list)  # map, awards, research, calls; empty means the usual place
    supply: SkipJsonSchema[str] = ""  # what a customer of ours sells: only winners of contracts that need it, see supplies.py
    trades: SkipJsonSchema[list[str]] = Field(default_factory=list)  # codes for public contracts, see concepts.py
    small_only: SkipJsonSchema[bool] = False  # no public bodies, no large groups
    reading: SkipJsonSchema[int] = 0  # with which understanding of requests the search ran last, see again.py
    picked: SkipJsonSchema[list[str]] = Field(default_factory=list)  # wishes chosen in the form, see choices.py

    @property
    def from_map(self) -> bool:
        return get(self.concept, self.mode).from_map

    def criteria(self) -> list[str]:
        """Everything a match has to fulfil, in a fixed order. Region is checked by the sources, not by the model."""
        kind = [f"Anstellungsart: {self.employment_type}"] if self.mode == "job_application" and self.employment_type and not self.from_map else []
        return kind + [self.exactly(m) for m in self.must_have if m.strip()]

    def exactly(self, wish: str) -> str:
        """Who needs somebody for criminal law and presses 'Fachanwalt' means one for criminal law, and none for inheritance."""
        fields = [m for m in self.must_have if re.fullmatch(r"[A-ZÄÖÜ][a-zäöüß]+recht", m)]
        return f"{wish} für {fields[0]}" if wish == "Fachanwalt" and len(fields) == 1 else wish

    def own_wishes(self) -> list[str]:
        """What would be nice in the user's own words or chosen in the form, without what the goal adds for everybody."""
        usual, low = {fold(n) for n in get(self.concept, self.mode).nice} - {fold(n) for n in self.picked}, fold(self.offer_summary)
        return [n for n in self.nice_to_have if n.strip() and (fold(n) not in usual or fold(n)[:6] in low)]

    def as_text(self) -> str:
        parts = [self.offer_summary, " ".join(self.keywords), " ".join(self.industries), " ".join(self.job_titles)]
        return " ".join(p for p in parts if p)


SYSTEM = """You help people reach the right organisations. Read the user's description and fill the
target profile. Be concrete and conservative: only use what the description says or clearly implies.
Write every field in the language of the description, for a German description in German. Regions are city names.
Mode meanings: job_application = the user looks for a job and wants to apply; sales = the user sells a
product or service; inquiry = the user asks organisations for something (a quote, a cooperation, a venue)."""


def build_profile(description: str, mode: str, llm: LLMProvider) -> TargetProfile:
    if not description.strip():
        raise ValueError("Bitte beschreibe, was du anbietest oder suchst.")
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}")
    profile = llm.complete(SYSTEM, f"Mode: {mode}\n\nDescription:\n{description.strip()}", TargetProfile)
    return profile.model_copy(update={"mode": mode})


KINDS = ("Werkstudent", "Praktikum", "Praktikant", "Ausbildung", "Vollzeit", "Teilzeit", "Minijob", "Studentenjob")


DEFAULT_RADIUS = {"job_application": 25, "sales": 10, "inquiry": 25}


EMPLOYMENT = ("Werkstudent", "Praktikum", "Ausbildung", "Vollzeit", "Teilzeit", "Minijob")
_STUDIES = re.compile(r"\b(?:([A-ZÄÖÜ]\w{2,}?)(?:s?-)?)?[Ss]tudent(?:in)?\b|\b[Ii]ch studiere(?:\s+(?:gerade\s+)?([A-ZÄÖÜ]\w{2,}))?")
_NOT_A_SUBJECT = {"Werk", "Master", "Bachelor", "Fern", "Austausch", "Gast", "Langzeit", "Vollzeit", "Teilzeit"}
_DONE = re.compile(r"\b(?:absolvent\w*|abgeschlossen\w*|fertig studiert|nach (?:dem|meinem) studium|ehemalig\w*)\b")


def employment_in(text: str) -> str:
    """The kind of employment somebody names. A student who names none looks for a job beside the studies, not for one as Senior Engineer."""
    low = fold(text)
    named = next((k for k in EMPLOYMENT if fold(k)[:7] in low), "")
    if not named and re.search(r"\b(?:nebenjob|ferienjob|aushilfs)\w*", low) and not subject_in(text):
        return "Minijob"
    return named or ("Werkstudent" if _STUDIES.search(text) and not _DONE.search(low) else "")


def subject_in(text: str) -> str:
    """'Informatikstudent', 'Ich studiere Informatik': the field the jobs should be in."""
    found = (m[1] or m[2] for m in _STUDIES.finditer(text))
    return next((x.removesuffix("s") if x.endswith("amts") else x for x in found if x and x not in _NOT_A_SUBJECT), "")


def strip_kind(title: str) -> str:
    """'Marketing-Praktikant' gives 'Marketing', 'Informatikstudent' gives 'Informatik': the employment type is searched separately."""
    title = subject_in(title) or title
    words = [w for w in re.split(r"[\s\-]+", title) if w and fold(w)[:7] not in {fold(k)[:7] for k in KINDS}]
    return title.strip() if len(words) == len(re.split(r"[\s\-]+", title.strip())) else " ".join(words)


def grounded(text: str, source: str) -> bool:
    """Most words of a requirement must come from the user (compared by word stem)."""
    words = [w[:5] for w in re.findall(r"[a-z0-9+#]+", fold(text)) if len(w) > 3 or w.isdigit()] or re.findall(r"[a-z0-9+#]+", fold(text))
    return bool(words) and sum(w in fold(source) for w in words) / len(words) >= 0.5


def _only_repeats(criterion: str, known: list[str]) -> bool:
    """'Café in Darmstadt' is no criterion: kind and place are searched for anyway."""
    stems = {w[:4] for x in known for w in re.findall(r"[a-z0-9]+", fold(x))}
    words = [w for w in re.findall(r"[a-z0-9]+", fold(criterion)) if len(w) > 3]
    return bool(words) and all(w[:4] in stems for w in words)


_DEMANDS = re.compile(
    r"\b(muss|muessen|nur|ohne|kein\w*|mindestens|hoechstens|maximal|pflicht|unbedingt|wichtig|ideal\w*|bis|ab|mit|must|without)\b|\d"
)


_SOFT = r"\b(gern\w*|am liebsten|am besten|bevorzugt|idealerweise|waere (?:schoen|gut)|vielleicht|eventuell|optional|wuenschenswert|moeglichst)\b"


def is_soft(criterion: str, low: str) -> bool:
    """'gern mit SPS-Programmierung' is a wish. As a must it would throw out most of the good matches."""
    words = [w[:8] for w in re.findall(r"[a-z0-9+#]+", fold(criterion)) if len(w) > 2]
    return any(re.search(rf"{_SOFT}[^.;,]*{re.escape(w)}", low) for w in words)


_CALLED = {  # how people call them, where the first letters of the official name are not enough
    "Arztpraxis": r"arztpra\w*|(?:haus)?aerzt\w*|(?:haus)?arzt|praxen|praxis",
    "Werkstatt": r"(?:auto|kfz-?)?werksta(?:tt|ett)\w*",
    "Solartechnik": r"solar(?!i)\w*|photovolt\w*",
    "Kinderarzt": r"kinder(?:arzt|aerzt)\w*",
    "Hautarzt": r"haut(?:arzt|aerzt)\w*|dermatolog\w*",
    "Augenarzt": r"augen(?:arzt|aerzt)\w*",
    "Frauenarzt": r"frauen(?:arzt|aerzt)\w*|gynaekolog\w*",
    "Orthopäde": r"orthopaed(?:e|en|in|ie)",
    "HNO-Arzt": r"hno\w*|hals-nasen\w*",
    "Urologe": r"urolog\w*",
    "Kardiologe": r"kardiolog\w*",
    "Neurologe": r"neurolog\w*",
    "Psychiater": r"psychiat\w*",
    "Kieferorthopäde": r"kieferorth\w*",
    "Zahnarzt": r"zahnaerzt\w*|zahnarzt\w*",
    "Cafe": r"cafes?",
    "Bar": r"bars?",
    "Kita": r"kitas?|kindergaert\w*|kindergart\w*",
    "Schule": r"(?:grund|real|gesamt|berufs)?schulen?|gymnasi\w*",
    "Club": r"clubs?",
    "Bank": r"banken|bank(?= (?:in|bei|nahe|oder)\b| *$)",
    "Anwalt": r"\w*anwaelt\w*|\w*anwalt\w*|kanzlei\w*",
    "Bäckerei": r"baecker\w*",
    "Schreiner": r"schreiner\w*|tischler\w*",
    "Immobilienmakler": r"immobilien\w*|makler\w*",
    "Physiotherapie": r"physio\w*",
    "Restaurant": r"restaurants?|gaststaett\w*|gasth(?:of|oef|aus|aeus)\w*|wirtsh\w*|lokal(?! (?:ein)?kauf| produz| erzeug)|lokale(?! [a-z]{4,})",
    "Hofladen": r"hofl(?:a|ae)den",
    "Autohaus": r"autoh(?:aus|aeuser)\w*",
    "Krankenhaus": r"krankenh(?:aus|aeuser)\w*|kliniken?|uni(?:versitaets)?-?klini\w*",
    "Hochschule": r"(?:fach)?hochschul\w*|universitaet(?!sklini|smediz)\w*",
    "Forschungsinstitut": r"forschungsinstitut\w*|instituten?",
    "Fitnessstudio": r"(?:fitness|yoga|sport|tanz)?studios?",
    "Friseur": r"friseur\w*|friseursalon\w*|salons?",
    "Elektronikreparatur": r"elektronikrepar\w*",
    "Metzgerei": r"metzger\w*|fleischer(?!satz|zeug)\w*",
    "Eisdiele": r"eisdiele\w*|eiscafes?",
    "Imbiss": r"imbiss\w*|schnellrestaurants?|doener(?:laeden|laden|bude\w*)",
    "Biergarten": r"biergaert\w*|biergarten\w*",
    "Getränkemarkt": r"getraenke fuer|getraenkem(?:ark|aerk)t\w*|getraenkehaend\w*",
    "Bioladen": r"biol(?:a|ae)den|biom(?:a|ae)rkt\w*|reformh\w*",
    "Weingut": r"weing(?:ut|uet)\w*|winzer\w*",
    "Kaffeerösterei": r"\w*roesterei\w*",
    "Reifenhandel": r"reifen(?:handel|haendler|service)\w*|(?:neue|gebrauchte|winter|sommer) ?reifen",
    "Motorradhändler": r"motorradh(?:aend|aus|aeus)\w*",
    "Handyladen": r"handyl(?:a|ae)den|handyshops?",
    "Elektronikmarkt": r"elektronik(?:m(?:a|ae)rkt|gesch|laeden|laden)\w*",
    "Schreibwarenladen": r"schreibwar\w*|papeteri\w*",
    "Geschenkeladen": r"geschenke?l(?:a|ae)den",
    "Küchenstudio": r"kuechen(?:studio|haus|haeus)\w*",
    "Änderungsschneiderei": r"aenderungsschneid\w*|naeherei\w*",
    "Gartencenter": r"gartencent\w*|gartenmaerkt\w*|baumschul\w*",
    "Schuhgeschäft": r"schuhgesch\w*|schuhl(?:a|ae)den",
    "Sonnenstudio": r"sonnenstud\w*|solarien|solarium",
    "Nagelstudio": r"nagelstud\w*|nagelsalon\w*",
    "Tattoostudio": r"tattoo(?:studio|shop|laeden|laden)\w*|taetowierer\w*",
    "Massagestudio": r"massage(?:studio|prax|salon)\w*",
    "Sanitätshaus": r"sanitaetsh\w*",
    "Hörakustiker": r"hoerakust\w*|hoergeraetea\w*",
    "Seniorenheim": r"(?:senioren|alten|alters|pflege)(?:heim|residenz|zentr|einricht)\w*",
    "Krankenkasse": r"krankenkass\w*",
    "Webdesigner": r"webdesigner\w*|(?:web|internet|digital)agentur\w*",
    "Grafikdesigner": r"grafikdesigner\w*|grafiker\w*|design(?:studio|buero|agentur)\w*",
    "Kurierdienst": r"kurierd\w*|kuriere?",
    "Finanzberater": r"finanzberater\w*|vermoegensberater\w*",
    "Sicherheitsdienst": r"sicherheits(?:dienst|firm)\w*|wachdienst\w*",
    "Detektei": r"detekt(?:ei|iv)\w*",
    "Hochzeitsplaner": r"hochzeitsplan\w*|wedding ?plan\w*",
    "Ofenbauer": r"ofenb\w*|ofensetz\w*|kaminb\w*",
    "Imkerei": r"imker\w*",
    "Taxiunternehmen": r"taxi(?:untern|betrieb|zentral)\w*",
    "Rathaus": r"rath(?:aus|aeus)\w*|(?:stadt|gemeinde)verwaltung\w*",
    "Partei": r"parteien",
    "Studentenwohnheim": r"(?:studenten|studierenden)?wohnheime?n?",
    "Golfplatz": r"golf(?:platz|plaetz|club|anlage)\w*",
    "Tennisverein": r"tennis(?:verein|club|klub|anlage)\w*",
    "Eishalle": r"eishalle\w*|eisbahn\w*",
    "Kulturzentrum": r"kulturzentr\w*|kulturh(?:aus|aeus)\w*",
    "Eventlocation": r"eventlo\w*|veranstaltungs(?:ort|raum|raeum)\w*|party(?:raum|raeum)\w*|festsa(?:al|ael)\w*|einen (?:raum|saal) fuer",
    "Musikverein": r"einen chor|ein orchester|eine blaskapelle|musikverein\w*|choere?n?|orchestern?|gesangverein\w*",
    "Atelier": r"ateliers?",
    "Pension": r"pensionen|gaesteh(?:aus|aeus)\w*",
    "Bauernhof": r"bauernh\w*|landwirte?n?",
    # nearly the whole name: "Jugendhilfe" is no Jugendherberge, "Sprachstörung" no Sprachschule and "Sportverletzung" no Sportverein
    "Kosmetikstudio": r"kosmetik\w*",
    "Pflegeeinrichtung": r"pflegeeinricht\w*",
    "Steuerberater": r"steuerberat\w*|steuerbuero\w*|steuerkanzlei\w*",
    "Versicherung": r"versicherung\w*|versicherer\w*",
    "Fahrschule": r"fahrschul\w*",
    "Einzelhandel": r"einzelh(?:andel|aendler)\w*",
    "Supermarkt": r"superm(?:a|ae)rkt\w*",
    "Bodenleger": r"bodenleg\w*",
    "Gerüstbau": r"geruest(?!et)\w*",
    "Raumausstatter": r"raumausstatt\w*",
    "Schuhmacher": r"schuhmach\w*",
    "Hausverwaltung": r"hausverwalt\w*",
    "Psychotherapie": r"psychother\w*",
    "Ferienwohnung": r"ferienwohn\w*|fewos?",
    "Jugendherberge": r"jugendherberg\w*",
    "Großhandel": r"grossh(?:andel|aendler)\w*",
    "Sportverein": r"sport(?:verein|club)\w*",
    "Spieleladen": r"spielel(?:a|ae)den",
    "Musikschule": r"musikschul\w*",
    "Sprachschule": r"sprachschul\w*",
    "Übersetzungsbüro": r"uebersetz\w*",
    "Hundeschule": r"hundeschul\w*",
    "Zoohandlung": r"zooh(?:andel|andlung|aendler)\w*",
    "Bootsverleih": r"bootsver(?:leih|miet)\w*",
    "Campingplatz": r"camping(?:pl(?:atz|aetze)\w*|anlagen?)",
    "Goldschmied": r"goldschmied\w*",
    "Heilpraktiker": r"heilpra(?:kt|x)\w*",
    "Zahntechniker": r"zahntechni\w*",
    "Gewerkschaft": r"gewerkschaft\w*",
    "Feuerwehr": r"feuerwehr\w*",
    "Handwerk": r"handwerk(?:er|ern|erin|erinnen|s|s?betrieb\w*|sfirm\w*)?",
    "Maler": r"maler(?!isch)\w*",
    "Behörde": r"behoerden?",
    # the first seven letters of these names are words of their own: Fenster, Beratung, Unternehmen, schneiden
    "Fensterbau": r"fensterbau\w*",
    "Fotograf": r"fotograf(?:en|in|innen|s)?|fotostudio\w*",
    "Energieberatung": r"energieberat\w*",
    "Sportgeschäft": r"sportgesch\w*|sportl(?:a|ae)den",
    "Reisebüro": r"reisebuero\w*",
    "Gemeindezentrum": r"gemeindez\w*|gemeindeh(?:aus|aeus)\w*|buergerh(?:aus|aeus)\w*",
    "Schneider": r"(?:mass|herren|damen|aenderungs)?schneider(?:ei|eien|in|innen|n|s)?",
    "Schlüsseldienst": r"schluesseld\w*|schluesselnot\w*",
    "Umzugsfirma": r"umzugs(?:f|unt|serv|untern)\w*|moebelpacker",
    "Tierarzt": r"tier(?:arzt|aerzt)\w*|tierklinik\w*",
    "Schwimmbad": r"schwimmb(?:ad|aed)\w*",
    "Museum": r"muse(?:um|en|ums)",
    "Unternehmensberatung": r"unternehmensberat\w*",
    "Buchhandlung": r"buchhand\w*|buchl(?:a|ae)den",
    "Hersteller": r"hersteller\w*|fabrik(?:en|ant\w*|verkauf\w*)?|produzenten?",
    "Druckerei": r"druckerei\w*",
    "Personalvermittlung": r"personalverm\w*|zeitarbeit\w*|personaldienst\w*|personalbera\w*|jobvermittl\w*|headhunter\w*",
    "Verein": r"vereinen?|verein",
    "Fahrradladen": r"fahrrad(?:l|gesch|h(?:a|ae)nd|werkst)\w*",
    "Tierpension": r"(?:tier|hunde|katzen)pension\w*",
    "Hundesalon": r"hundesalon\w*|hundefriseur\w*",
    "Wäscherei": r"waescherei\w*|textilreinigung\w*",
    "Autovermietung": r"autovermiet\w*|mietwagen\w*|autoverleih\w*",
    "Werkzeugverleih": r"werkzeugver(?:l|m)\w*",
    "Fahrradverleih": r"fahrradver(?:l|m)\w*",
    "Beratungsstelle": r"beratungsst\w*",
    "Zoo": r"zoos?",
    "Freizeitpark": r"freizeitp\w*|vergnuegungsp\w*",
    "Escape-Room": r"escape\w*(?:[- ]rooms?)?",
    "Kletterhalle": r"kletterh\w*|klettern|boulder\w*",
    "Yogastudio": r"yoga\w*",
    "Reitstall": r"reit(?:stall|staell|stund|schul(?!zentr)|unterricht|en|kurs|zentr|anlage)\w*|reiterh\w*|ponyh\w*",
    "Möbelhaus": r"moebel(?:h(?:aus|aeus|andel|aendl)|gesch|l(?:a|ae)den|markt|maerkt|center|discount)\w*",
    "Modegeschäft": r"modegesch\w*|bekleidungsgesch\w*|boutiquen?|kleiderl(?:a|ae)den",
    "Weinhandlung": r"weinhand\w*|weinl(?:a|ae)den",
    "Spielzeugladen": r"spielzeugl\w*|spielwaren\w*",
    "Musikgeschäft": r"musikgesch\w*|musikh(?:aus|aeus)\w*|musikalienh\w*",
    "Baumarkt": r"baum(?:ark|aerk)t\w*",
    "Schmiede": r"schmiede|schmieds?|(?:huf|kunst)schmied\w*",
    "Töpferei": r"toepferei\w*|keramikwerkst\w*",
    "Kartbahn": r"kart(?:bahn|fahren|cent)\w*",
    "Hebamme": r"hebammen?",
    "Elektriker": r"elektro?(?:iker|betrieb|firm|installat|meister|technik|handwerk)\w*|elektriker\w*",
    "Blumenladen": r"blumenl(?:a|ae)den|blumengesch\w*|florist\w*",
    "Sporthalle": r"(?:sport|turn|mehrzweck)halle\w*",
    "Kirche": r"kirchen?",
    "Zeitung": r"\w*zeitung(?:en)?|lokalblatt|tagesblatt",
    "Radio": r"radio(?:s|sender\w*|stationen)?",
}
_TOWARDS = (
    r"\b(?:wer (?:baut|montiert|macht|installiert)|dass|bei|von|an|fuer|suchen?|sucht"
    r"|erreichen|anschreiben|beliefern|finden|brauchen?|moechten?|ansprechen)\s+"
)
_THEIRS = r"(?:unser\w*|mein\w*|eigen\w*)\s+(?:\w+\s+)?"


def _addressed(low: str) -> list[str]:
    """Kinds of businesses named as a target: 'bei Schreinereien', 'an Restaurants'. 'Unsere Bäckerei' is the user's own."""
    after = " | ".join(m[1] for m in re.finditer(rf"(?={_TOWARDS}((?:[\w-]+[\s,]*){{1,4}}))", low))
    return _kinds(re.sub(rf"\b{_THEIRS}\w+", " ", after))


def _kinds(low: str) -> list[str]:
    """In the order of the form, so that the same request always gives the same list."""
    from reachpilot.named import kinds_in  # both need the names of the map source, and that needs the profile
    from reachpilot.sources.kinds import INDUSTRY_NAMES

    found = {name for name, _, _ in kinds_in(low)}
    return [n for n in INDUSTRY_NAMES if n in found]


def trades_in(text: str, plan: Concept) -> list[str]:
    """Kinds of businesses for a search in the open data: those addressed, the usual ones, or any named ('Wir vermitteln Elektriker').
    Who answers a call for offers is asked for their own trade: a painter who works for schools looks for painting jobs."""
    low = fold(text)
    addressed = _addressed(low)
    said = _kinds(low)
    return [n for n in said if n not in addressed] if "calls" in plan.sources else addressed or plan.industries or said


_TOPIC = re.compile(
    r"\b(?:entwickeln?|entwickelt|erforschen|erforscht|forschen? (?:an|zu)|arbeiten? an|zum Thema|im Bereich|rund um)\s+"
    r"(?:eine?[nmr]?\s+|die\s+|den\s+|das\s+)?"
    r"((?:[a-zäöüß]+e[nrs]?\s+)?[A-ZÄÖÜ][\w-]+(?:\s+(?:und|für|aus|in der|im)\s+[A-ZÄÖÜ][\w-]+)?)"
)


def topics_in(text: str) -> list[str]:
    """'Wir entwickeln Batteriespeicher', 'die an Wasserstoff forschen': what a research project should be about."""
    found = [m[1] for m in _TOPIC.finditer(text)] + [m[1] for m in re.finditer(r"\ban\s+([A-ZÄÖÜ][\w-]+)\s+(?:forschen|arbeiten)", text)]
    return [x for x in dict.fromkeys(found) if not is_known_word(x) and not re.match(r"Partner|Projekt|Kunde|Firma|Betrieb|Neue", x)][:3]


def _places(guessed: list[str], description: str, usual: list[str]) -> list[str]:
    """Kinds of businesses the user named win; then the guess of the model or the usual ones for this concept."""
    from reachpilot.named import SIGHTS  # both need the names of the map source, and that needs the profile
    from reachpilot.sources.kinds import is_known_industry

    low = fold(description)
    named = [n for n in _addressed(low) if n in usual or n not in SIGHTS]
    if named or not usual:  # "Gesundheitswesen" is on no map, "Arztpraxen" are
        return named or [g for g in guessed if is_known_industry(g)] or guessed
    others = re.sub(rf"\b{_THEIRS}\w+", " ", low)  # "unser Sportverein" asks for no sports shops
    return [g for g in guessed if fold(g)[:6] in low] or [u for u in usual if fold(u)[:5] in others] or usual


_ENGLISH = {"food", "with", "for", "the", "and", "seating", "area", "available", "possible", "options", "option", "place", "space"}


def in_own_words(criterion: str, description: str) -> str:
    """The model sometimes answers in English: 'terrace', 'vegan food'. The form must show the words of the user."""
    said = re.findall(r"[\w-]+", description)
    folded = {fold(w): w for w in said}
    out, foreign = [], False
    for word in re.findall(r"[\w-]+", criterion):
        low = fold(word)
        like = next((w for f, w in folded.items() if len(low) > 4 and f[:4] == low[:4] and w[:1].isupper()), "")
        if low in _ENGLISH and low not in folded:
            foreign = True
        elif low not in folded and like and not any(f.startswith(low[:6]) for f in folded):
            foreign = True
            out.append(like)
        else:
            out.append(word)
    return " ".join(out) if foreign and out else criterion


def either_or(must: list[str], low: str) -> list[str]:
    """'Ein WG-Zimmer oder eine kleine Wohnung' is one demand with two ways to meet it, not two demands."""
    out: list[str] = []
    for m in must:
        first = re.escape(fold(out[-1]).split(" oder ")[-1][:8]) if out else ""
        if first and re.search(rf"{first}[^.;,]{{0,30}}\boder\b[^.;,]{{0,20}}{re.escape(fold(m)[:8])}", low):
            out[-1] = f"{out[-1]} oder {m}"
        else:
            out.append(m)
    return out


def seats(description: str, must: list[str]) -> list[str]:
    """'Hochzeit mit 60 Gästen': the size of the group decides, and the model forgets it now and then."""
    m = re.search(r"\b(\d{1,4})\s+(?:gaest|person|leute|kinder|teilnehm|mann\b)", fold(description))
    return [f"Platz für {m[1]} Personen"] if m and int(m[1]) >= 8 and not any(m[1] in x for x in must) else []


_FIELD = re.compile(
    r"\b(?:\w*stelle\w*|\w*job|arbeit|praktikum|\w*praktikum|ausbildung|tätigkeit)\s+(?:in der|im bereich|in|im|als|für|zum|zur)\s+"
    r"([^.;!?]+?)(?=\s+(?:im raum|in der nähe|rund um|bei|bis|ab|mit|und suche)\b|\s+in\s+[A-ZÄÖÜ]|[.;!?]|$)",
    re.I,
)


def named_fields(text: str) -> list[str]:
    """'eine Werkstudentenstelle in KI, Daten oder Backend im Raum Frankfurt': the fields in the user's own words, none left out."""
    m = _FIELD.search(text)
    parts = re.split(r",|\boder\b|\bund\b|/", m[1]) if m else []
    parts = [re.sub(r"^(?:der|die|das|einem?|einer|dem)\s+", "", x.strip(), flags=re.I) for x in parts]
    return [x for x in parts if x[:1].isupper() and len(x.split()) <= 3][:4] or [x for x in [subject_in(text)] if x]


def early_guess(text: str, mode: str, concept: str) -> TargetProfile | None:
    """Place and kind of business as far as code can read them, to ask the map while the model still reads the description."""
    plan, low = get(concept, mode), fold(text)
    place = re.search(r"\b(?:in|aus|bei|um|Raum|nahe|nach)\s+([A-ZÄÖÜ][\wäöüß-]+(?: am Main| im Breisgau)?)", text)
    kinds = _places([], text, plan.industries) or usual_places(concept)
    if mode == "audience" or not place or not kinds or is_known_word(place[1]):
        return None
    radius = plan.radius or DEFAULT_RADIUS.get(mode, 25)
    if "km" in low or "umkreis" in low:
        return None
    return TargetProfile(mode=mode, offer_summary=text, concept=concept, industries=kinds, regions=[place[1]], radius_km=radius)


def is_known_word(name: str) -> bool:
    """'in Teilzeit', 'bei Schreinereien' name no town."""
    from reachpilot.sources.kinds import is_known_industry

    return is_known_industry(name) or fold(name)[:7] in {fold(k)[:7] for k in KINDS}


def draft_profile(description: str, mode: str, llm: LLMProvider, concept: str = "") -> TargetProfile:
    """First guess for the intake form. The user corrects and completes it before any search."""
    try:
        profile = build_profile(description, mode, llm)
    except LLMError as e:
        logging.getLogger(__name__).warning("profile draft failed: %s", e)
        plan = get(concept, mode)
        known = {"industries": plan.industries, "must_have": plan.must, "nice_to_have": plan.nice, "exclusions": plan.no}
        return TargetProfile(mode=mode, offer_summary=description.strip(), concept=concept, **known, **from_goal(plan))
    low = fold(description)
    # a guessed place would silently search in the wrong city: keep only places the user wrote
    said = set(re.findall(r"[a-z]+", low))
    regions = [r for r in profile.regions if r[:1].isupper() and (re.findall(r"[a-z]+", fold(r)) or [""])[0] in said]
    exclusions = [x for x in profile.exclusions if fold(x)[:6] in low]  # "no freelancers" was invented, not asked for
    searched = [*profile.regions, *profile.industries, *get(concept, mode).industries]
    # "Ich bin gelernte Tischlerin" is no demand on the businesses: without a demanding word nothing is a must
    must = [m for m in profile.must_have if _DEMANDS.search(low) and grounded(m, low) and not _only_repeats(m, searched)]
    must = [in_own_words(m, description) for m in must]
    must = either_or(must, low)
    if mode == "inquiry":
        must += seats(description, must)
        must += [d for d in diets_in(get(concept, mode).industries, description) if not any(fold(d)[:5] in fold(m) for m in must)]
    soft = [m for m in must if is_soft(m, low)]
    must = [m for m in must if m not in soft]
    kind = employment_in(description) if mode == "job_application" else ""
    radius = profile.radius_km if "km" in low or "umkreis" in low else get(concept, mode).radius or DEFAULT_RADIUS[mode]
    titles = [strip_kind(t) for t in profile.job_titles] if mode == "job_application" else []
    named = named_fields(description) if mode == "job_application" else []
    titles = list(dict.fromkeys(t for t in [*named, *titles] if t and fold(t) not in {fold(r) for r in regions}))
    goal = description.strip() if len(description) <= 600 else profile.offer_summary  # the user's own words lose nothing
    plan = get(concept, mode)
    places = _places(profile.industries, description, plan.industries) or (usual_places(concept) if mode != "job_application" else [])
    if set(plan.sources) - {"map"}:
        places = trades_in(description, plan)
    return profile.model_copy(
        update={
            "offer_summary": goal,
            "job_titles": titles,
            "regions": regions,
            "exclusions": list(dict.fromkeys([*exclusions, *get(concept, mode).no])),
            "nice_to_have": [n for n in dict.fromkeys([*soft, *profile.nice_to_have, *get(concept, mode).nice]) if n not in must],
            "must_have": list(dict.fromkeys([*must, *get(concept, mode).must])),
            "employment_type": kind or get(concept, mode).employment,
            "radius_km": radius,
            "details": "",
            "concept": concept,
            "use_documents": mode == "job_application",  # for anything else they may belong to another project
            "industries": narrowed(places, description, freely=mode == "inquiry"),
            "keywords": topics_in(description) if plan.sources else profile.keywords,
            "max_results": 40,
            "max_drafts": 5,
        }
        | from_goal(get(concept, mode))
    )


def from_goal(plan: Concept) -> dict:
    """What the goal knows and nobody has to type: where to look, and which companies are meant."""
    return {"sources": list(plan.sources), "trades": list(plan.trades), "small_only": plan.small}


def missing_fields(profile: TargetProfile, has_csv: bool = False) -> list[str]:
    """Fields without which a search cannot be precise. The search does not start while one of them is empty."""
    out = []
    if not profile.offer_summary.strip():
        out.append("offer_summary")
    if profile.mode == "job_application" and not profile.from_map:
        if not profile.job_titles:
            out.append("job_titles")
        if not profile.regions and not profile.remote_ok:
            out.append("regions")
    elif not has_csv:  # without a kind of business the map cannot be asked, the open data can
        needed = ("industries", "regions") if (profile.sources or ["map"]) == ["map"] else ("regions",)
        out += [f for f in needed if not getattr(profile, f)]
    return out
