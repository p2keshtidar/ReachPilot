"""The shortest searches of all: the name of a place and a town. 1,088 of them were typed, from Achsvermessung to Zoohandlung, and three out of ten
led somewhere else: a Finanzamt to tax advisers, a Schlosser to castles, and "Wir wollen ..." to a wool shop."""

import json

import pytest

from reachpilot.concepts import BY_ID
from reachpilot.instant import instant_profile
from reachpilot.intent import _OF_KIND, _begins_with_it, by_place, find_goals, micro_goal
from reachpilot.named import kinds_in
from reachpilot.short import in_short, short
from reachpilot.sources.kinds import INDUSTRY_NAMES
from reachpilot.sources.own_map import Area


def understood(text):
    goal = micro_goal(text, find_goals(text)[0].id)
    return goal, instant_profile(text, BY_ID[goal].mode, goal)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Facharzt für Orthopädie in Mainz", "Orthopäde in Mainz"),
        ("Fachärztin für Haut- und Geschlechtskrankheiten in Mainz", "Hautarzt und Geschlechtskrankheiten in Mainz"),
        ("Praxis für Physiotherapie in Mainz", "Physiotherapie in Mainz"),
        ("Studio für Tattoos in Mainz", "Tattoostudio in Mainz"),
        ("Salon für Hunde in Mainz", "Hundesalon in Mainz"),
        ("Schule für Tanz in Mainz", "Tanzschule in Mainz"),
        ("Werkstatt für Motorräder in Mainz", "Motorradwerkstatt in Mainz"),
        ("Agentur für Werbung in Mainz", "Werbeagentur in Mainz"),
        ("Geschäft für Übergrößen in Mainz", "Übergrößen in Mainz"),  # the word of the user, because a match has to show it
        ("Wo gibt es in Mainz ein Fachgeschäft für Angelbedarf?", "Wo gibt es in Mainz ein Angelladen?"),
        ("Spezialist für Knieoperationen in Mainz", "Knieoperationen in Mainz"),
        ("Obst- und Gemüseladen in Mainz", "Obstladen und Gemüseladen in Mainz"),
        ("Anwalt für Straf- und Verkehrsrecht", "Anwalt für Strafrecht und Verkehrsrecht"),
        # who offers something, looks for work or serves others keeps the own words
        ("Ich bin Facharzt für Orthopädie und suche eine Praxis", "Ich bin Facharzt für Orthopädie und suche eine Praxis"),
        ("Stelle als Facharzt für Orthopädie", "Stelle als Facharzt für Orthopädie"),
        ("Wir sind ein Verein für Bogenschießen", "Wir sind ein Verein für Bogenschießen"),
        ("Steuerberater für Zahnärzte", "Steuerberater für Zahnärzte"),
        ("Suche einen Fachmann für mein Haus", "Suche einen Fachmann für mein Haus"),
        ("Raum für 30 Personen", "Raum für 30 Personen"),
    ],
)
def test_the_short_name_of_the_same_thing(text, said):
    assert short(text) == said


def test_every_kind_of_place_is_found_by_its_own_name():
    """Whoever types nothing but a kind of place and a town gets that kind, whatever goal the rest of the app takes it for."""
    wrong = {}
    for kind in INDUSTRY_NAMES:
        text = f"{kind} in Mainz"
        goal = by_place(text)
        found = instant_profile(text, BY_ID[goal].mode, goal) if goal else None
        if not found or kind not in found.industries or not set(found.must_have) <= {kind, "Reparatur"}:
            wrong[kind] = found and (found.industries, found.must_have)
    # "Gericht" is a dish too, "Weiterbildung" what one looks for in a school, "Software" and "Hersteller" are asked for by those who offer something,
    # and the last three have two names in one
    known = {"Gericht", "Weiterbildung", "Software", "Hersteller", "Garten- und Landschaftsbau", "DJ und Unterhaltung", "Patentanwalt"}
    assert set(wrong) <= known, wrong


def test_every_goal_of_a_kind_exists():
    assert {goal for goal in _OF_KIND.values() if goal not in BY_ID} == set()
    assert {kind for kind in _OF_KIND if kind not in INDUSTRY_NAMES} == set()


@pytest.mark.parametrize(
    ("typed", "goal", "kind", "must"),
    [
        ("Finanzamt", "person-beratungsstelle-finden", "Finanzamt", []),
        ("Arbeitsamt", "person-beratungsstelle-finden", "Jobcenter", []),
        ("Schlosser", "person-handwerker-finden", "Schlosserei", ["Schlosser"]),
        ("Sanitär", "person-handwerker-finden--klempner", "Klempner", []),
        ("Kaminkehrer", "person-handwerker-finden", "Schornsteinfeger", []),
        ("Rechtsanwalt", "person-anwalt-finden", "Anwalt", []),
        ("Werbeagentur", "company-dienstleister-finden--website-und-werbung", "Werbeagentur", []),
        ("Taxi", "company-dienstleister-finden--transport", "Taxiunternehmen", []),
        ("Mieterverein", "person-beratungsstelle-finden", "Mieterverein", []),
        ("Frauenhaus", "person-beratungsstelle-finden", "Frauenberatungsstelle", []),
        ("Nachtclub", "person-tisch-reservieren--bar", "Club", []),
        ("Burger", "person-tisch-reservieren--restaurant", "Burgerrestaurant", []),
        ("Straußwirtschaft", "person-tisch-reservieren--restaurant", "Straußwirtschaft", ["Straußwirtschaft"]),
        ("Minigolf", "person-ausflug-planen--spiel-und-spannung", "Minigolf", []),  # and no birthday party for a child
        ("Uhrmacher", "person-gegenstaende-reparieren--schmuck-und-uhren", "Uhrmacher", ["Uhrmacher"]),  # nor does it have to say "Reparatur"
        ("Endokrinologe", "person-praxis-finden--facharzt", "Endokrinologe", []),
        ("Paartherapie", "person-praxis-finden--psychotherapie", "Psychotherapie", ["Paartherapie"]),
        ("Pferdetierarzt", "person-praxis-finden--tierarzt", "Tierarzt", ["Pferdetierarzt"]),
        ("Waschsalon", "person-reinigung-finden--kleidung-und-teppiche", "Waschsalon", ["Waschsalon"]),
        ("Persischer Supermarkt", "person-geschaeft-finden", "Orientalischer Supermarkt", ["Persisch"]),
        ("Reisepass beantragen", "person-beratungsstelle-finden", "Rathaus", []),
        ("Feuerwerk", "person-geschaeft-finden", "Feuerwerk", []),
        ("Erste-Hilfe-Kurs", "person-kurs-oder-schule-finden", "Erste-Hilfe-Kurs", ["Erste-Hilfe-Kurs"]),
        ("CNC-Fräsen", "company-lieferanten-finden--hersteller", "Zerspanungstechnik", ["CNC-Fräsen"]),
    ],
)
def test_the_name_of_a_place_and_a_town(typed, goal, kind, must):
    found, p = understood(f"{typed} in Mainz")
    assert (found.removeprefix("firms-"), p.industries[0], p.must_have) == (goal, kind, must)


@pytest.mark.parametrize(
    "words",
    [
        "wir wollen heiraten",
        "ein super angebot",
        "das wurde uebersehen",
        "wir parken hier",
        "jugendhilfe",
        "sprachstoerung",
        "sportverletzung",
        "hausverkauf",
        "pflegeeltern",
        "ferienwoche",
        "steuerbonus",
        "bodenleben",
        "moebellift",
        "einzelheiten",
        "grosshansdorf",
        "versichert",
        "er wird es dir schildern",
        "lokale produkte",
        "handwerkliches geschick",
    ],
)
def test_words_that_name_no_place(words):
    """The first seven letters of a name were enough: "Jugendhilfe" was a Jugendherberge and "Sprachstörung" a Sprachschule."""
    assert kinds_in(words) == ()


@pytest.mark.parametrize(
    ("text", "kinds", "must", "nice"),
    [
        ("Café im Museum in Mainz", ["Cafe"], [], ["Museum"]),
        ("Friseur im Einkaufszentrum in Mainz", ["Friseur"], [], ["Einkaufszentrum"]),
        ("Restaurant neben dem Kino in Mainz", ["Restaurant"], [], ["Kino"]),
        ("Kita in der Nähe der Hochschule in Mainz", ["Kita"], [], ["Hochschule"]),
        ("Museum mit Café in Mainz", ["Museum"], ["Café"], []),
        ("Hotel mit Sauna in Mainz", ["Hotel"], ["Sauna"], []),
    ],
)
def test_a_second_place_only_says_where(text, kinds, must, nice):
    _, p = understood(text)
    assert p.industries == kinds and p.must_have == must and p.nice_to_have[: len(nice)] == nice


def test_names_written_apart():
    for text, name in {"fahrad werkstat Mainz": "fahrradwerkstatt Mainz", "Haus Arzt in Mainz": "Hausarzt in Mainz", "Wein Bar": "Weinbar"}.items():
        assert in_short(text) == name
    for text in ("alte Schule", "in Bar zahlen", "Sushi Bar", "Sport Verein", "ein Haus Platz"):  # no kind of place, or known as two words
        assert in_short(text) == text


def test_who_asks_and_what_a_sentence_is_about():
    def kinds(text, goal):
        return instant_profile(text, BY_ID[goal].mode, goal).industries

    assert kinds("Wir wollen ein Haus finanzieren", "firms-person-finanzierung-und-versicherung") == ["Bank", "Versicherung"]
    assert kinds("Das Finanzamt hat mir geschrieben", "firms-person-steuerberater-finden") == ["Steuerberater"]
    assert kinds("Unsere Gärtnerei möchte städtische Parks pflegen", "firms-company-oeffentliche-auftraggeber") == ["Behörde"]
    assert kinds("Zusammenarbeit mit Schulen und Kitas", "firms-group-andere-vereine-und-traeger--schulen-und-kitas") == ["Schule", "Kita"]
    assert by_place("Webdesigner sucht Firmenkunden") == by_place("Verein sucht Räume") == ""
    p = instant_profile("Kinderarzt, der neue Patienten nimmt, Mainz", "inquiry", "firms-person-praxis-finden--facharzt")
    assert p.must_have == ["neue Patienten"]


def test_when_the_name_decides_and_when_the_sentence_does():
    for text in ("Kita mit langen Öffnungszeiten", "Chor in Mainz", "Dachfenster tauschen in Mainz"):
        assert _begins_with_it(text), text
    for text in ("Lastenrad für den Betrieb", "Chor wächst", "Park erhalten"):  # company bicycles, one's own choir, and a petition
        assert not _begins_with_it(text), text


@pytest.mark.parametrize(
    ("kind", "tags", "yes"),
    [
        ("Drechsler", {"name": "Lotto Drechsler", "shop": "kiosk"}, False),
        ("Drechsler", {"name": "Drechslerei Beispiel", "shop": "art"}, True),
        ("Bettengeschäft", {"name": "Betty Beispiel", "shop": "clothes"}, False),
        ("Bettengeschäft", {"name": "Betten Beispiel", "shop": "furniture"}, True),
        ("Tauchschule", {"name": "Autoservice Taucha", "shop": "car_repair"}, False),
        ("Tauchschule", {"name": "Tauchclub Beispiel", "leisure": "sports_centre"}, True),
        ("Schadstoffsanierung", {"name": "Friseur Schimmelpfennig", "shop": "hairdresser"}, False),
        ("Umsonstladen", {"name": "Kerstins Geschenkestübchen", "shop": "gift"}, False),
        ("Umsonstladen", {"name": "Umsonstladen Beispielstadt", "shop": "charity"}, True),
        ("Virtual-Reality-Halle", {"name": "VR PLUS Markt", "shop": "trade"}, False),
        ("Freikirche", {"name": "Pfarrheim St. Johannes Baptist", "office": "parish"}, False),
        ("Pferderennbahn", {"name": "Radrennbahn Beispielstadt", "leisure": "stadium"}, False),
        ("Fernsehreparatur", {"name": "TV Beispielstadt 1890", "club": "sport"}, False),
        ("Kammer", {"name": "Versicherungskammer Beispiel", "office": "insurance"}, False),
        ("Schifffahrt", {"name": "Wasserstraßen- und Schifffahrtsamt", "office": "government"}, False),
        ("Burgerrestaurant", {"name": "Würzburger Hof", "amenity": "restaurant"}, False),
        ("Ringerverein", {"name": "TSV Beispielringen", "club": "sport"}, False),
        ("Skiverleih", {"name": "Hello Skin", "shop": "beauty"}, False),
        ("Makerspace", {"name": "Phone Repair", "shop": "mobile_phone"}, False),
    ],
)
def test_names_that_only_sound_like_it(kind, tags, yes):
    """Read off the names of a quarter of all places in Germany before a kind was added."""
    assert bool(Area([("node", 1, 50.0, 8.0, json.dumps(tags))]).of([kind])) == yes
