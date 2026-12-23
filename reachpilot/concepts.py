"""What people want to achieve. Each concept picks an engine (mode) and brings its own questions, places and wording.

Two doors: "firms" reaches selected businesses one by one, "people" reaches many at once."""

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
        kinds=["Checkliste", "Einblick", "Frage", "Angebot"],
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
]
BY_ID = {c.id: c for c in ALL}
DEFAULT = {"job_application": "job", "sales": "customers", "inquiry": "offers", "audience": "offer"}


def get(concept: str, mode: str = "") -> Concept:
    """Searches from before concepts existed only know their mode."""
    return BY_ID.get(concept) or BY_ID[DEFAULT.get(mode, "customers")]
