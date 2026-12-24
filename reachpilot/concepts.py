"""What people want to achieve. A base plan picks an engine (mode) and brings its own questions, places and wording.

Two doors: "firms" reaches selected businesses one by one, "people" reaches many at once. The base plans below hold wording and
rhythm; catalog.txt arranges them into a tree of areas, goals and micro goals for persons, companies and groups."""

import re
from pathlib import Path

from pydantic import BaseModel, Field

Text = tuple[str, str]  # German, English


class Concept(BaseModel):
    id: str
    door: str  # firms | people
    mode: str  # job_application | sales | inquiry | audience
    title: Text
    hint: Text
    example: str
    questions: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)  # suggested places, only filled in if the user named none
    ask: str = ""  # last sentence of a message
    call: str = ""  # question at the end of a phone call
    kinds: list[str] = Field(default_factory=list)  # rhythm of a posting plan
    from_map: bool = False  # job applications to businesses from the map instead of the job board
    single: bool = False  # one text instead of a plan over weeks
    tip: Text = ("", "")
    radius: int = 0
    # set for entries of the tree
    base: str = ""
    who: str = ""  # person | company | group
    area: Text = ("", "")
    goal: Text = ("", "")
    micro: Text = ("", "")
    must: list[str] = Field(default_factory=list)
    nice: list[str] = Field(default_factory=list)  # hints that somebody is a good match, looked for on their website
    no: list[str] = Field(default_factory=list)  # words in a name that rule somebody out
    employment: str = ""
    platforms: list[str] = Field(default_factory=list)
    words: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)  # where to look: map, awards, research, calls; empty means the usual place
    trades: list[str] = Field(default_factory=list)  # beginnings of the European codes for public contracts (CPV)
    small: bool = False  # only small and medium-sized companies
    roles: list[str] = Field(default_factory=list)  # who decides about it
    field: str = ""  # what the user deals with, after "mit": "der Forschungszulage"

    @property
    def plan(self) -> str:
        """Name of the base plan, also for entries of the tree."""
        return self.base or self.id


ALL = [
    Concept(
        id="job",
        door="firms",
        mode="job_application",
        title=("Stelle finden", "Find a job"),
        hint=("Ausgeschriebene Stellen suchen, prüfen und bewerben", "Search open positions, check them and apply"),
        example="Ich bin Pflegefachkraft und suche eine Teilzeitstelle in Mainz, ohne Nachtdienst.",
        questions=[
            "Was hast du gelernt, und wie weit bist du?",
            "Wie viele Stunden pro Woche, und ab wann?",
            "Welche Aufgaben machst du am liebsten?",
        ],
    ),
    Concept(
        id="initiative",
        door="firms",
        mode="job_application",
        title=("Initiativ bewerben", "Apply on your own initiative"),
        hint=("Betriebe anschreiben, die gerade keine Stelle ausgeschrieben haben", "Write to businesses without an open position"),
        example="Ich bin gelernte Tischlerin und möchte mich bei Schreinereien im Raum Kassel vorstellen.",
        questions=["Was hast du gelernt, und was hast du schon gemacht?", "Wie viele Stunden pro Woche, und ab wann?"],
        ask="Haben Sie Bedarf, jetzt oder in den nächsten Monaten? Über ein kurzes Gespräch freue ich mich.",
        call="Haben Sie gerade Bedarf, und an wen darf ich meine Unterlagen schicken?",
        from_map=True,
    ),
    Concept(
        id="customers",
        door="firms",
        mode="sales",
        title=("Kunden gewinnen", "Win customers"),
        hint=("Betriebe finden, die dein Angebot brauchen", "Find businesses that need what you offer"),
        example="Ich verkaufe ein Online-Reservierungssystem für Restaurants in Frankfurt. Ideal sind Betriebe ohne eigene Online-Buchung.",
        questions=["Welches Problem löst dein Angebot?", "Woran erkennst du einen idealen Kunden?", "Wie groß soll der Betrieb sein?"],
        ask="Hätten Sie nächste Woche zehn Minuten für ein kurzes Gespräch?",
        call="Darf ich Ihnen kurz zeigen, wie das bei Ihnen aussehen könnte?",
    ),
    Concept(
        id="clients",
        door="firms",
        mode="sales",
        title=("Firmen mit Anlass finden", "Find companies with an occasion"),
        hint=("Firmen, die gerade einen Auftrag gewonnen haben oder an etwas Neuem forschen", "Companies that just won a contract or run a project"),
        example="",
        questions=["Welche Ergebnisse kannst du belegen?", "Was ist an deinem Angebot anders?", "Was kostet der erste Schritt?"],
        ask="Darf ich Sie dazu anrufen? Eine kurze Antwort per E-Mail genügt.",  # a letter may ask for the consent a call needs
        call="Darf ich Ihnen kurz zeigen, wie das bei Ihnen aussehen könnte?",
        small=True,
        radius=50,
        tip=(
            "Gesucht wird in amtlichen offenen Daten: gewonnene öffentliche Aufträge und laufende EU-Forschungsprojekte. "
            "Damit hast du für jede Firma einen echten Grund, dich zu melden.",
            "The search uses official open data: public contracts just awarded and running EU research projects. "
            "So you have a real reason to get in touch with every company.",
        ),
    ),
    Concept(
        id="tenders",
        door="firms",
        mode="inquiry",
        title=("Öffentliche Aufträge finden", "Find public contracts"),
        hint=("Laufende Ausschreibungen von Städten, Behörden und Kliniken", "Open calls of towns, authorities and hospitals"),
        example="",
        questions=["Was genau bietet ihr an?", "Wie groß darf ein Auftrag höchstens sein?", "Welche Nachweise habt ihr schon?"],
        ask="Bitte nehmen Sie uns auch in den Kreis der Firmen auf, die Sie bei kleineren Aufträgen direkt anfragen. An wen wenden wir uns dafür?",
        call="Wer ist bei Ihnen für die Ausschreibung zuständig, und wo kann man Fragen dazu stellen?",
        radius=50,
        tip=(
            "Maßgeblich sind immer die Unterlagen der Vergabestelle. Fragen zu einer laufenden Ausschreibung stellst du auf deren Plattform.",
            "Only the documents of the contracting body count. Questions about an open call go through its own platform.",
        ),
    ),
    Concept(
        id="partners",
        door="firms",
        mode="inquiry",
        title=("Partner finden", "Find partners"),
        hint=("Betriebe für eine Zusammenarbeit gewinnen", "Win businesses for a cooperation"),
        example="Ich bin Hochzeitsfotografin in Trier und suche Floristen und Locations, mit denen ich mich gegenseitig empfehle.",
        questions=["Was bringst du in die Zusammenarbeit ein?", "Was hat der Partner davon?", "Wie soll die Zusammenarbeit anfangen?"],
        ask="Können Sie sich eine Zusammenarbeit vorstellen? Ich stelle Ihnen die Idee gern in einem kurzen Gespräch vor.",
        call="Mit wem darf ich über eine Zusammenarbeit sprechen?",
    ),
    Concept(
        id="sponsors",
        door="firms",
        mode="inquiry",
        title=("Sponsoren finden", "Find sponsors"),
        hint=("Unterstützung für Verein, Projekt oder Veranstaltung", "Support for a club, project or event"),
        example="Unser Fußballverein in Hanau sucht Sponsoren für neue Trikots der Jugendmannschaft.",
        questions=["Wofür genau ist das Geld oder die Sachspende?", "Was bekommt der Sponsor dafür?", "Bis wann braucht ihr eine Zusage?"],
        industries=["Bank", "Autohaus", "Versicherung", "Supermarkt", "Sportgeschäft"],
        ask="Können Sie sich vorstellen, uns zu unterstützen? Einzelheiten schicke ich Ihnen gern.",
        call="Wer entscheidet bei Ihnen über Sponsoring?",
    ),
    Concept(
        id="offers",
        door="firms",
        mode="inquiry",
        title=("Angebote einholen", "Get quotes"),
        hint=("Dienstleister und Handwerker anfragen", "Ask service providers and trades"),
        example="Ich suche einen Elektriker in Koblenz, der in einem Altbau mit 80 Quadratmetern die Leitungen erneuert.",
        questions=["Was genau soll gemacht oder geliefert werden?", "Bis wann?", "Welches Budget hast du?"],
        ask="Können Sie mir dafür ein Angebot machen, oder brauchen Sie noch Angaben?",
        call="Übernehmen Sie so etwas, und wie komme ich an ein Angebot?",
    ),
    Concept(
        id="venue",
        door="firms",
        mode="inquiry",
        title=("Raum finden", "Find a venue"),
        hint=("Orte für Feier, Kurs oder Treffen anfragen", "Ask for a place for a party, course or meeting"),
        example="Ich suche ein Restaurant in Frankfurt für unsere Weihnachtsfeier mit 40 Personen.",
        questions=["An welchem Datum, und wie lange?", "Was braucht ihr vor Ort (Essen, Technik, Barrierefreiheit)?", "Welches Budget habt ihr?"],
        industries=["Eventlocation", "Restaurant", "Hotel"],
        ask="Ist das bei Ihnen möglich, und was würde es kosten?",
        call="Haben Sie dafür Platz, und mit wem kann ich das besprechen?",
    ),
    Concept(
        id="press",
        door="firms",
        mode="inquiry",
        title=("Presse ansprechen", "Contact the press"),
        hint=("Zeitungen und Radiosender in deiner Region", "Newspapers and radio stations in your region"),
        example="Wir eröffnen im Mai in Gießen ein Reparaturcafé und möchten, dass die Lokalpresse darüber berichtet.",
        questions=["Was ist neu oder besonders daran?", "Wann passiert es?", "Wen können Journalisten sprechen oder fotografieren?"],
        industries=["Zeitung", "Radio"],
        ask="Ist das ein Thema für Sie? Für Fragen und Fotos stehe ich gern bereit.",
        call="Wer betreut bei Ihnen lokale Themen?",
    ),
    Concept(
        id="offer",
        door="people",
        mode="audience",
        title=("Angebot bekannt machen", "Promote an offer"),
        hint=("Beiträge für Produkt, Laden oder Dienstleistung", "Posts for a product, shop or service"),
        example="Ich eröffne im März ein kleines Café mit Kinderecke in Mainz und möchte, dass Eltern in der Umgebung davon erfahren.",
        kinds=["Einblick", "Frage", "Einblick", "Angebot"],
    ),
    Concept(
        id="event",
        door="people",
        mode="audience",
        title=("Veranstaltung bewerben", "Promote an event"),
        hint=("Countdown bis zum Termin, mit Datum in jedem Beitrag", "Countdown to the date"),
        example="Unser Chor gibt ein Konzert in der Stadtkirche Darmstadt und wir möchten viele Gäste erreichen.",
        kinds=["Termin", "Einblick", "Frage", "Termin", "Einblick", "Termin"],
    ),
    Concept(
        id="hire",
        door="people",
        mode="audience",
        title=("Mitarbeiter finden", "Find staff"),
        hint=("Beiträge, mit denen sich Bewerber bei dir melden", "Posts that make applicants contact you"),
        example="Unsere Bäckerei in Fulda sucht eine Verkäuferin in Teilzeit und eine Auszubildende.",
        kinds=["Stelle", "Checkliste", "Einblick", "Stelle"],
    ),
    Concept(
        id="visible",
        door="people",
        mode="audience",
        title=("Von Arbeitgebern gefunden werden", "Get found by employers"),
        hint=("Beiträge, die zeigen, was du kannst", "Posts that show what you can do"),
        example="Ich bin Mediengestalterin und möchte von Agenturen in Köln gesehen werden.",
        kinds=["Einblick", "Frage", "Einblick", "Angebot"],
    ),
    Concept(
        id="members",
        door="people",
        mode="audience",
        title=("Mitglieder oder Helfer gewinnen", "Win members or helpers"),
        hint=("Für Verein, Initiative oder Ehrenamt", "For a club, initiative or voluntary work"),
        example="Unser Sportverein in Offenbach sucht neue Mitglieder für die Volleyballgruppe.",
        kinds=["Aufruf", "Frage", "Einblick", "Checkliste"],
    ),
    Concept(
        id="topic",
        door="people",
        mode="audience",
        title=("Für ein Thema bekannt werden", "Become known for a topic"),
        hint=("Regelmäßig nützliche Beiträge, fast ohne Werbung", "Useful posts, hardly any advertising"),
        example="Ich berate Vermieter zu Nebenkosten und möchte, dass man mich bei dem Thema kennt.",
        kinds=["Checkliste", "Frage", "Einblick", "Frage"],
    ),
    Concept(
        id="selling",
        door="people",
        mode="audience",
        title=("Kunden über LinkedIn gewinnen", "Win customers on LinkedIn"),
        hint=("Beiträge, nach denen Entscheider dich kennen und fragen", "Posts that make decision makers know you and ask"),
        example="",
        kinds=["Frage", "Checkliste", "Einblick", "Frage", "Checkliste", "Angebot"],
        platforms=["LinkedIn"],
        tip=(
            "Vier von fünf Beiträgen helfen, einer wirbt. Antworte auf jeden Kommentar am selben Tag: daraus werden Gespräche.",
            "Four out of five posts help, one advertises. Answer every comment on the same day: that is where conversations start.",
        ),
    ),
    Concept(
        id="local",
        door="people",
        mode="inquiry",
        title=("Vor Ort sichtbar werden", "Be visible locally"),
        hint=("Orte finden, die deinen Flyer oder Aushang zeigen", "Find places that display your flyer or poster"),
        example="Wir bieten kostenlose Deutschkurse in Worms an und suchen Orte, die unseren Aushang zeigen.",
        questions=["Was steht auf dem Aushang, und wie groß ist er?", "Von wann bis wann soll er hängen?"],
        industries=["Bibliothek", "Gemeindezentrum", "Cafe", "Bäckerei", "Apotheke"],
        ask="Dürfen wir bei Ihnen einen Aushang machen oder Flyer auslegen?",
        call="Darf bei Ihnen ein Aushang hängen, und wen frage ich dafür?",
    ),
    Concept(
        id="advisor",
        door="firms",
        mode="inquiry",
        title=("Beratung finden", "Find an adviser"),
        hint=("Fachleute für Recht, Steuern und Geld", "Experts for law, tax and money"),
        example="",
        questions=["Worum geht es, in zwei Sätzen und ohne Namen?", "Gibt es eine Frist?", "Welche Unterlagen hast du schon?"],
        ask="Übernehmen Sie so etwas, und was kostet ein erstes Gespräch?",
        call="Übernehmen Sie so etwas, und wann wäre ein erster Termin möglich?",
        tip=(
            "Schreib hier keine Namen, Aktenzeichen oder Einzelheiten hinein. Die gehören erst ins persönliche Gespräch.",
            "Do not write names, case numbers or details here. Keep them for the personal conversation.",
        ),
    ),
    Concept(
        id="appointment",
        door="firms",
        mode="inquiry",
        title=("Termin oder Platz finden", "Find an appointment or place"),
        hint=("Praxen, Kitas und Pflege", "Practices, nurseries and care"),
        example="",
        questions=["Ab wann brauchst du den Termin oder Platz?", "An welchen Tagen passt es?"],
        ask="Haben Sie freie Termine oder Plätze, oder gibt es eine Warteliste?",
        call="Haben Sie freie Termine oder Plätze, oder gibt es eine Warteliste?",
        tip=(
            "Schreib keine Diagnosen in die Nachricht. In dringenden Fällen hilft der ärztliche Dienst unter 116117, bei Lebensgefahr 112.",
            "Do not put diagnoses into the message. In Germany call 116117 for urgent cases and 112 in an emergency.",
        ),
    ),
    Concept(
        id="housing",
        door="firms",
        mode="inquiry",
        title=("Räume finden", "Find premises"),
        hint=("Makler und Verwaltungen anfragen", "Ask agents and property managers"),
        example="",
        questions=["Ab wann, und wie lange?", "Was ist dir wichtig (Lage, Größe, Ausstattung)?", "Wie viel darf es im Monat kosten?"],
        ask="Haben Sie etwas Passendes, oder darf ich mich vormerken lassen?",
        call="Haben Sie gerade etwas Passendes?",
    ),
    Concept(
        id="investors",
        door="firms",
        mode="inquiry",
        title=("Investoren finden", "Find investors"),
        hint=("Kapitalgeber und Förderer ansprechen", "Contact investors and funders"),
        example="",
        questions=["Was habt ihr schon erreicht?", "Wie viel Geld braucht ihr, und wofür?", "Was unterscheidet euch von anderen?"],
        ask="Passt das zu Ihrem Schwerpunkt? Eine kurze Zusammenfassung schicke ich Ihnen gern.",
        call="Wer schaut sich bei Ihnen neue Vorhaben an?",
        radius=50,
        tip=(
            "Die Karte kennt nur wenige Investoren. Lade am besten zusätzlich eine eigene Liste als CSV hoch.",
            "The map knows only a few investors. Best upload your own list as CSV as well.",
        ),
    ),
    Concept(
        id="suppliers",
        door="firms",
        mode="inquiry",
        title=("Lieferanten finden", "Find suppliers"),
        hint=("Hersteller, Großhändler und Erzeuger", "Manufacturers, wholesalers and producers"),
        example="",
        questions=["Welche Menge braucht ihr, und wie oft?", "Welche Qualität oder Siegel sind wichtig?", "Bis wann?"],
        ask="Können Sie uns beliefern, und wie sehen Preise und Mindestmengen aus?",
        call="Beliefern Sie Betriebe wie uns, und wer ist dafür zuständig?",
        radius=40,
    ),
    Concept(
        id="resellers",
        door="firms",
        mode="sales",
        title=("Händler finden", "Find resellers"),
        hint=("Läden und Großhändler, die dein Produkt anbieten", "Shops and wholesalers that carry your product"),
        example="",
        questions=["Was verdient der Händler daran?", "In welche Läden passt das Produkt?", "Gibt es Muster?"],
        ask="Können Sie sich vorstellen, unser Produkt anzubieten? Ein Muster bringe ich gern vorbei.",
        call="Wer entscheidet bei Ihnen über neue Produkte?",
    ),
    Concept(
        id="places",
        door="people",
        mode="inquiry",
        title=("Gruppen und Orte finden", "Find groups and places"),
        hint=("Vereine und Treffpunkte in deiner Nähe", "Clubs and meeting places near you"),
        example="",
        questions=["Was machst du gern?", "An welchen Tagen hast du Zeit?"],
        industries=["Sportverein", "Gemeindezentrum", "Bibliothek"],
        ask="Darf ich einfach einmal vorbeikommen, und gibt es dafür einen festen Tag?",
        call="Darf ich einfach einmal vorbeikommen, und wann passt es am besten?",
    ),
    Concept(
        id="wanted",
        door="people",
        mode="audience",
        title=("Gesuch schreiben", "Write a notice"),
        hint=("Text für Aushang, Kleinanzeige oder Nachbarschaft", "Text for a notice board, classified ad or neighbourhood app"),
        example="",
        kinds=["Gesuch"],
        platforms=["Aushang", "Kleinanzeige"],
        single=True,
        tip=(
            "Nenne in öffentlichen Texten keine Adresse. Trefft euch beim ersten Mal an einem belebten Ort.",
            "Do not give your address in public texts. Meet in a busy place the first time.",
        ),
    ),
    Concept(
        id="dating",
        door="people",
        mode="audience",
        title=("Partner finden", "Find a partner"),
        hint=("Ehrlicher Text über dich, für Erwachsene", "An honest text about you, for adults"),
        example="",
        kinds=["Profil"],
        platforms=["Profiltext", "Kleinanzeige"],
        single=True,
        tip=(
            "Nur für Erwachsene. Lass Nachnamen, Adresse und Arbeitgeber weg. Schick niemandem Geld, den du nicht getroffen hast.",
            "For adults only. Leave out surname, address and employer, and never send money to somebody you have not met.",
        ),
    ),
    Concept(
        id="survey",
        door="people",
        mode="audience",
        title=("Teilnehmer finden", "Find participants"),
        hint=("Für Umfrage, Test oder Studie", "For a survey, test or study"),
        example="",
        kinds=["Aufruf", "Einblick", "Aufruf"],
    ),
    Concept(
        id="donate",
        door="people",
        mode="audience",
        title=("Unterstützung sammeln", "Collect support"),
        hint=("Spenden oder Unterschriften", "Donations or signatures"),
        example="",
        kinds=["Aufruf", "Einblick", "Einblick", "Aufruf"],
        tip=(
            "Sag genau, wofür das Geld oder die Unterschrift ist und wer dahintersteht.",
            "Say exactly what the money or signature is for and who is behind it.",
        ),
    ),
]
WHO: dict[str, Text] = {
    "person": ("Als Privatperson", "As a private person"),
    "company": ("Als Firma oder Selbstständiger", "As a company or self-employed"),
    "group": ("Als Verein, Projekt oder Initiative", "As a club, project or initiative"),
}


def _slug(text: str) -> str:
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _parts(line: str) -> tuple[Text, str, dict[str, str]]:
    """'Deutsch | English > base | key=value; key=value'"""
    german, english, *rest = (x.strip() for x in line.split("|"))
    english, _, base = english.partition(">")
    attributes = dict(x.strip().split("=", 1) for x in "|".join(rest).split(";") if "=" in x)
    return (german, english.strip()), base.strip(), attributes


def _with(concept: Concept, a: dict[str, str]) -> Concept:
    lists = {"ind": "industries", "must": "must", "nice": "nice", "no": "no", "plat": "platforms", "from": "sources", "role": "roles"}
    new: dict = {field: [x.strip() for x in a[key].split(",")] for key, field in lists.items() if key in a}
    new["words"] = concept.words + [x.strip() for x in a.get("words", "").split(",") if x.strip()]
    if "cpv" in a:
        new["trades"] = a["cpv"].split()
    if "small" in a:
        new["small"] = a["small"] == "yes"
    if "km" in a:
        new["radius"] = int(a["km"])
    if "with" in a:
        new["field"] = a["with"]
    if "type" in a:
        new["employment"] = a["type"]
    if "ex" in a:
        new["example"] = a["ex"]
    if "tip" in a:
        german, _, english = a["tip"].partition(" / ")
        new["tip"] = (german.strip(), english.strip())
    return concept.model_copy(update=new)


def load_tree(text: str) -> list[Concept]:
    plans, out = {c.id: c for c in ALL}, []
    door = who = ""
    area: Text = ("", "")
    goal = None
    for number, line in enumerate(text.splitlines(), 1):
        mark, body = line.strip()[:1], line.strip()[1:].strip()
        if not body or mark == "#":
            continue
        try:
            if mark == "@":
                door, who = (x.strip() for x in body.split(","))
            elif mark == "=":
                area = _parts(body)[0]
            elif mark == "-":
                name, base, a = _parts(body)
                place = {"id": f"{door}-{who}-{_slug(name[0])}", "base": base, "door": door, "who": who, "area": area, "goal": name, "title": name}
                goal = _with(plans[base].model_copy(update=place), a)
                out.append(goal)
            elif mark == "*":
                name, _, a = _parts(body)
                place = {"id": f"{goal.id}--{_slug(name[0])}", "micro": name, "title": (f"{goal.goal[0]}: {name[0]}", f"{goal.goal[1]}: {name[1]}")}
                out.append(_with(goal.model_copy(update=place), a))
        except (KeyError, ValueError, AttributeError) as e:
            raise ValueError(f"catalog.txt, Zeile {number}: {line.strip()!r} ({e})") from e
    return out


TREE = load_tree((Path(__file__).parent / "catalog.txt").read_text(encoding="utf-8"))
BY_ID = {c.id: c for c in [*ALL, *TREE]}
DEFAULT = {"job_application": "job", "sales": "customers", "inquiry": "offers", "audience": "offer"}


def usual_places(concept: str) -> list[str]:
    """Kinds of businesses of all sub-goals, as long as they are few: a hairdresser or a beauty salon, but not all trades at once."""
    found = list(dict.fromkeys(i for c in TREE if c.id.startswith(f"{concept}--") for i in c.industries))
    return found if len(found) <= 3 else []


def get(concept: str, mode: str = "") -> Concept:
    """Searches from before concepts existed only know their mode."""
    return BY_ID.get(concept) or BY_ID[DEFAULT.get(mode, "customers")]
