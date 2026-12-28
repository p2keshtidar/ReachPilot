"""What was wrong when every match of 263 real searches was read by eye: words that only look like the wish, places that only look like the kind,
wishes that got lost, and far places in front of near ones."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from reachpilot.agent.fit import check_fit, known_of
from reachpilot.app import create_app
from reachpilot.choices import defaults, questions_of
from reachpilot.concepts import TREE
from reachpilot.db import init_db
from reachpilot.instant import instant_profile, own_things
from reachpilot.intent import find_goals, micro_goal
from reachpilot.models import Campaign, FitResult, Organisation, Score
from reachpilot.named import kinds_in
from reachpilot.pipeline import run_campaign
from reachpilot.profile import TargetProfile, missing_fields
from reachpilot.said import in_english
from reachpilot.services import make_services
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.sources.exact import EXACT, is_other
from reachpilot.sources.own_map import Area, OwnMap, matches, write
from reachpilot.told import forbidden, told


@pytest.mark.parametrize(
    ("wish", "page", "yes"),
    [
        ("Hund", "Der Grundstein wurde vor Hunderten von Jahren gelegt.", False),
        ("Hund", "Hunde willkommen", True),
        ("Wolle", "Autohaus Wollertz", False),
        ("Wolle", "Wolle und Garne", True),
        ("Locken", "Viele Anbieter locken neue Kunden an", False),
        ("Locken", "Wellen & Locken", True),
        ("Reifen", "Käse, den wir lange reifen lassen", False),
        ("Reifen", "Winterreifen", True),
        ("Bad", "Muster Naturstein, Bad Vilbel", False),
        ("Bad", "Ihr neues Bad vom Fachmann", True),
        ("Band", "Die Bandbreite meiner Arbeiten", False),
        ("Maß", "Begleiten der Maßnahmen", False),
        ("Maß", "Möbel nach Maß", True),
        ("afro", "Kunst aus Südafrika: südafrikanische Masken", False),
        ("Medien", "medien@beispiel.de", False),
        ("Medien", "Abende über Kinder und Medien", True),
        ("Instagram", "Folgt uns auf Instagram!", False),
        ("Instagram", "Social-Media-Marketing für Hotels", True),
        ("Kaffee", "Kaffee und Tee kostenlos", False),
        ("Kaffee", "bei einer Tasse Kaffee", False),
        ("Kaffee", "Rohkaffee aus Peru", True),
        ("Spielecke", "Essen mit Kindern wird zum Kinderspiel.", False),
        ("Pool", "Hallenbad in Wittenhofen", False),
        ("Pool", "vorbei an der Halle und dem Schwimmbad vorbei", False),
        ("Pool", "Vorbei an Halle und Schwimmbad geht es zu uns", False),
        ("Pool", "Hallenbad in Wittenhofen (Ozonhallenbad)", False),
        ("Pool", "Pool in ruhiger Lage", True),
        ("Farbe", "Entfernt Blitze und reduziert die Farbe", False),
        ("Balkon", '"Low Angle Foto Von Balkonen"', False),
        ("Schloss", "x\ny\nHotel mit Blick auf die Altstadt und dem Heidelberger Schloss.", False),
        ("Schloss", "x\nGasthaus zur Burg, Musterstadt", False),
        ("Schloss", "x\nBurg Beispiel, Musterstadt", True),
        ("Schloss", "x\ny\nFeiern Sie bei uns im Schloss", True),
        ("iPhone Display", "Handy Reparatur Beispiel", True),
        ("Batteriespeicher", "Next generation of Li-ion batteries", True),
        ("selbst schmieden", "Trauringe im Kurs selbst geschmiedet", True),
        ("selbst schmieden", "Chili in selbstgemachten Saucen", False),
        ("selbst nähen", "Selbstgenähte Taschen im Laden", False),
        ("selbst nähen", "Taschen selbst nähen", True),
        ("Chor", "Mit den Babys singen und spielen", False),
        ("Chor", "Der Gesangverein probt dienstags", True),
        ("Brazilian Jiu Jitsu", "Joseph Pilates trainierte Jiu-Jitsu mit seinem Bruder", False),
        ("Brazilian Jiu Jitsu", "BJJ für Anfänger", True),
        ("Masterarbeit", "to send me promotional emails", False),
        ("Kita", "Evangelischer Kindergarten Beispiel", True),
        ("Kita", "Behandlung der Kinderhaut", False),
        ("Pool", "### https://www.example.org/haeuser-mit-pool/kroatien/", False),
        ("Google Ads", "Air + Sea Services", False),
        ("Startups", "Grundstücke und Neubau", False),
        ("Straße", "Beispielstraße 5", False),
        ("Straße", "Erneuerung der Fahrbahn", True),
        ("Website", "Diese Website gehört zum Verein", False),
        ("Website", "Webdesign und Betreuung", True),
        ("Probenraum", "Hier geht es zur Raumanfrage", True),
        ("Proberaum", "Hier geht es zur Raumanfrage", False),  # a band is too loud for a gallery
        ("Hund", "Darf ich meinen Hund mitbringen?\nJa, Hunde sind willkommen.", True),
        ("Hund", "Darf ich meinen Hund mitbringen?\nLeider nein, wegen der Allergiker.", False),
        ("Hund", "Darf ich meinen Hund mitbringen?\nWann kann ich einziehen?", False),
        ("Hund", "Haustierfreie Ferienwohnung am See", False),
        ("Ankauf", "Wird Ware auch angekauft?\nNein, wir leben von Spenden.", False),
        ("Schimmel", "Haben Sie Schimmel in der Wohnung?", True),  # an offer in disguise
        ("Rückenschmerzen", "Endlich rückenschmerzfrei leben", True),
        ("Pool", "Kostenloser Eintritt in das Hallenbad der Stadt", False),
        ("Schwimmkurs", "gleich neben dem Kinderschwimmbecken", False),
        # half a word that says nothing alone
        ("Onlinekurs", "Online-Terminbuchung", False),
        ("Onlinekurs", "Deutsch als Online-Kurs", True),
        ("Workshops", "Due to maintenance work", False),
        ("Förderverein", "Schule mit Förderschwerpunkt", False),
        ("Nähkurs", "ganz in der Nähe", False),
        ("Nähkurs", "Nähkurse für Anfänger", True),
        ("Grundschule", "aus diesem Grund", False),
        # another word with the same beginning or end
        ("Tagungen", "24 Stunden am Tag", False),
        ("Tagungen", "Tagungsraum für 40", True),
        ("Führungen", "Geschäftsführung: A. Beispiel", False),
        ("Führungen", "Führungen für Gruppen", True),
        ("Aktionen", "Redaktion", False),
        ("Vereine", "Termine nach Vereinbarung", False),
        ("Vereine", "Sportvereine", True),
        ("Kuchen", "Küchen nach Maß", False),
        ("Ford", "Förderung", False),
        ("Ford", "Ford-Vertragswerkstatt", True),
        ("Mini", "Minijob", False),
        ("Text", "Textilien", False),
        ("Kunst", "Fenster aus Kunststoff", False),
        ("Deutsch", "in ganz Deutschland", False),
        ("Frauen", "Ihre Ansprechpartnerin: Frau Beispiel", False),
        ("Herren", "Herrenmode", True),
        ("Reinigung", "Textilreinigung", True),  # "Text" is no "Textil", but this is a cleaner all the same
        ("Reinigung", "Vereinigung der Freunde", False),
        ("Aufzug", "Fahrstuhl vorhanden", True),
        ("Stühle", "Fahrstuhl vorhanden", False),
        ("Sucht", "Familie sucht Wohnung", False),
        ("Sucht", "Hilfe bei Sucht", True),
        ("Bad", "Stuttgart-Bad Cannstatt", False),  # this one broke the whole search
        ("Bad", "Baden-Württemberg", False),
        ("Bad", "Badsanierung aus einer Hand", True),
        ("vor Ort", "Vorwort", False),
        ("vor Ort", "Beratung vor Ort", True),
        ("mit Fahrer", "wir fahren mit dem Rad", False),
        ("Keyboard", "keyboard_arrow_down", False),
        ("Messen", "Die Messe Frankfurt ist in zehn Minuten zu erreichen", False),
        ("Messen", "Hotel Beispiel Frankfurt Messe", False),
        ("Messen", "Messen und Kongresse", True),
        # the word is there, but the words around it speak of something else
        ("Vereine", "Unser Portfolio vereint Lösungen für Büros", False),
        ("Vereine", "Sportvereinen helfen wir gern", True),
        ("Soziales", "Folgen Sie uns: Soziale Netzwerke", False),
        ("Soziales", "Soziale Projekte in der Stadt", True),
        ("kostenlos", "Abonniere hier kostenlos unseren Newsletter", False),
        ("kostenlos", "Die Teilnahme ist kostenlos. Parkplätze sind am Haus", True),
        ("barrierefrei", "Barrierefreiheit", False),  # the page every website has since 2025
        ("barrierefrei", "Erklärung zur Barrierefreiheit", False),
        ("barrierefrei", "Barrierefreiheit: Der Eingang ist ebenerdig", True),
        ("barrierefrei", "Der Zugang ist barrierefrei", True),
        ("Umsatzsteuer", "Umsatzsteuer-Identifikationsnummer: DE000000000", False),
        ("Umsatzsteuer", "80 Euro zuzüglich Umsatzsteuer", False),
        ("Umsatzsteuer", "Wir übernehmen Ihre Umsatzsteuervoranmeldung", True),
        ("Fachanwalt", "Fachanwaltsordnung (FAO)", False),
        ("Fachanwalt", "Fachanwältin für Mietrecht", True),
        ("Absätze", "Verantwortlich gemäß § 10 Absatz 3", False),
        ("Absätze", "Neue Absätze und Sohlen", True),
        ("kostenlos", "Kostenlose Parkplätze vor dem Haus", False),
        ("kostenlos", "Laden Sie die kostenlose Zoom-App", False),
        ("kostenlos", "Unsere Beratung ist kostenlos", True),
        ("anonym", "zu anonymen statistischen Zwecken", False),
        ("anonym", "auf Wunsch auch anonym", True),
        ("Küche", "Warme Küche von 12 bis 21 Uhr", False),
        ("Küche", "Unsere Küche setzt auf frische Zutaten", False),
        ("Küche", "Unsere Küche ist voll ausgestattet", True),
        ("Küche", "Ferienwohnung mit Küche und Bad", True),
        ("Türkisch", "für türkische Geschäftspartner", False),
        ("Italienisch", "Genießen Sie unsere italienischen Spezialitäten", True),  # the same word asks for a kitchen
        ("Messen", "Direkt am Messegelände", False),
        ("Türkisch", "Beratung in türkischer, arabischer und englischer Sprache", True),
        ("Türkisch", "Wir sprechen türkisch", True),
        ("glutenfrei", "Selbstverständlich ohne Glutamat", False),
        ("glutenfrei", "auf Wunsch ohne Gluten", True),
        ("Garten", "Wohnung mit Wintergarten", False),
        ("Garten", "Garten und Terrasse", True),
        ("Ruderclub", "Laufband und Rudergerät", False),
        ("Ruderclub", "Ruderverein Beispielstadt", True),
        ("Transporter", "Behindertentransport", False),
        ("Transporter", "Kleintransporter ab 60 Euro", True),
        ("freie Plätze", "sobald ein Platz frei wird", False),
        ("freie Plätze", "Aktuell sind Plätze frei", True),
        ("unabhängige Beratung", "geprüft von unabhängigen Instituten", False),
        ("unabhängige Beratung", "Ihr unabhängiger Versicherungsmakler", True),
        # read in the second pass through all forms
        ("Netzwerk", "Folgen Sie uns: Soziale Netzwerke", False),
        ("Netzwerk", "Wir planen Ihr Netzwerk", True),
        ("Familien", "Seit 1920 ein Familien\u00adunternehmen", False),
        ("Familien", "Familien\u00adfreundliche Zimmer", True),
        ("Familien", "Geschützt und familiär", False),
        ("Teilzeit", "Langzeitkonto, Altersteilzeit", False),
        ("Teilzeit", "Vollzeit oder Teilzeit", True),
        ("Umsatzsteuer", "360 Euro zuzüglich 19 % Umsatzsteuer", False),
        ("Garten", "Schnitzel mit Gartensalat", False),
        ("Garten", "Konzert im Schlossgarten", False),
        ("Garten", "Kaffee in unserem Garten", True),
        ("Werkzeug", "Gastronomischer Leiter des Hauses", False),
        ("Werkzeug", "Leitern und Gerüste zu mieten", True),
        ("Vorlesen", "Vorlesungen im Sommersemester", False),
        ("Radfahren", "Einradfahren", False),
        ("Autokauf", "unter Ausschluss des UN-Kaufrechts", False),
        ("Forschung", "ein Marktforschungsinstitut", False),
        ("Pflege", "Kontaktpflege zu Vereinen", False),
        ("Betriebsführung", "Führung von Konten", False),
        ("Betriebsführung", "Führungen durch die Brauerei", True),
        ("Video", "Einbetten von Videos", False),
        ("Absätze", "Null Absatz. Volle Freiheit.", False),
        ("Auftragsverarbeitung", "Abschluss eines Vertrages über Auftragsverarbeitung", False),
        ("Auftragsverarbeitung", "Wir prüfen Verträge zur Auftragsverarbeitung", True),
        ("Touristen", "Omnibus und Touristik", False),
        ("Vereine", "Individuell und doch Vereint", False),
        ("Unternehmen", "ein Familienunternehmen seit 25 Jahren", False),
        ("Umwelt", "Umweltplakette", False),
        ("Kultur", "Wir leben eine Kultur, in der wir voneinander lernen", False),
        ("Bildung", "zur Bildung von Eigentum", False),
        ("Bildung", "Bildung für alle", True),
        ("Messen", "Zimmer für Messe-Besucher", False),
        ("Küche", "gehobener, aber bodenständiger Küche", False),
        ("kostenlos", "Kostenlose Spins und Cashback", False),
        ("barrierefrei", "Hinweis zur Barrierefreiheit", False),
        ("barrierefrei", "Inhalte zunehmend barrierefrei zu gestalten", False),
        ("barrierefrei", "Unser Haus ist barrierefrei", True),
    ],
)
def test_words_that_only_look_like_the_wish(wish, page, yes):
    assert bool(told(wish, page)) == yes


def test_the_name_of_a_ministry_says_nothing_about_who_is_paid_by_it():
    page = "Verein Beispiel\nWillkommen\nGefördert vom Bundesministerium für Familie, Senioren, Frauen und Jugend"
    assert not told("Senioren", page) and not told("Frauen", page)
    assert told("Umwelt", "Ministerium für Umwelt\nStartseite")  # its own name does


def test_words_of_the_map_are_quoted_as_such():
    p = TargetProfile(mode="inquiry", offer_summary="Anwalt", industries=["Anwalt"], must_have=["Arbeitsrecht"], regions=["Ulm"])
    raw = {"office": "lawyer", "description": "Familienrecht;Verkehrsrecht;Strafrecht;Arbeitsrecht", "operator": "Kanzlei Beispiel"}
    fit = check_fit(p, Candidate(name="Kanzlei Beispiel", source="openstreetmap", source_url="x", raw=raw), "Herzlich willkommen", None)
    assert fit.criteria[0]["evidence"] == "Laut Karte: Familienrecht, Verkehrsrecht, Strafrecht, Arbeitsrecht"
    assert in_english(fit.criteria[0]["evidence"]).startswith("According to the map: ")


def test_every_look_alike_contains_what_it_is_mistaken_for():
    lines = [x for x in Path("reachpilot/unlike.txt").read_text(encoding="utf-8").splitlines() if x.strip() and x[0] != "#"]
    for line in lines:
        looked_for, longer = ([w.strip() for w in half.split(",")] for half in line.split(":"))
        assert all(any(x in piece for x in looked_for) for piece in longer), line


def test_a_no_to_the_question_is_an_answer_too():
    page = "Darf ich meinen Hund mitbringen?\nLeider nein, wegen der Allergiker.\nGibt es Parkplätze?\nJa, direkt vor der Tür."
    assert forbidden("Hund", page) == "Darf ich meinen Hund mitbringen? Leider nein, wegen der Allergiker." and not forbidden("Parkplatz", page)
    assert told("Parkplatz", page) == "Gibt es Parkplätze? Ja, direkt vor der Tür."
    assert forbidden("Hund", "Rauch- und haustierfreie Wohnung") and not forbidden("Schmerzen", "Schmerzfreie Behandlung")


@pytest.mark.parametrize(
    ("kind", "tags", "other"),
    [
        ("Turnverein", {"name": "Fit in Bewegung", "sport": "gymnastics", "leisure": "sports_centre"}, True),
        ("Turnverein", {"name": "Sportzentrum", "sport": "gymnastics", "club": "sport"}, False),
        ("Turnverein", {"name": "TSV Beispiel", "sport": "gymnastics", "leisure": "sports_centre"}, False),
        ("Volleyballverein", {"name": "Beispiel Arena", "leisure": "stadium", "sport": "volleyball"}, True),
        ("Wollladen", {"name": "Autohaus Wollertz", "shop": "car"}, True),
        ("Radio", {"name": "Radio Beispiel", "amenity": "studio"}, False),
        ("Radio", {"name": "Beispiel Records", "amenity": "studio"}, True),
        ("Unternehmensberatung", {"name": "Beratung zum Bürgergeld", "office": "consulting"}, True),
        ("Unternehmensberatung", {"name": "Beispiel Unternehmensberatung und Personal", "office": "consulting"}, False),
        ("Personalvermittlung", {"name": "Jobcenter Beispielstadt", "office": "employment_agency"}, True),
        ("Kinderarzt", {"name": "Praxis für Kinder- und Jugendpsychiatrie", "amenity": "doctors"}, True),
        ("Kinderarzt", {"name": "Kinderarztpraxis und Kinderkardiologie", "amenity": "doctors"}, False),
        ("Rathaus", {"name": "Finanzamt Beispielstadt", "office": "government"}, True),
        ("Bäckerei", {"name": "Finanzamt", "office": "government"}, False),
        ("Studentenwohnheim", {"name": "Corps Beispielia", "building": "dormitory"}, True),
        ("Studentenwohnheim", {"name": "Männerwohnheim am Hafen", "building": "dormitory"}, True),
        ("Studentenwohnheim", {"name": "Haus C", "building": "dormitory"}, False),
    ],
)
def test_places_that_only_look_like_the_kind(kind, tags, other):
    assert is_other([kind], tags) == other


@pytest.mark.parametrize(
    ("kind", "tags"),
    [
        # the letters of one word inside another one: found by reading the names of 2.35 million places
        ("Urologe", {"name": "Praxis für Neurologie", "amenity": "doctors", "healthcare:speciality": "neurology"}),
        ("Orthopäde", {"name": "Praxis für Kieferorthopädie", "amenity": "dentist"}),
        ("Lungenarzt", {"name": "Nibelungen-Praxis", "amenity": "doctors"}),
        ("Ruderclub", {"name": "Schützenbruderschaft Beispielstadt", "club": "sport"}),
        ("Eishalle", {"name": "Kreissporthalle", "leisure": "sports_hall"}),
        ("Tanzschule", {"name": "Repräsentanz Konstanz", "office": "company"}),
        ("Stoffladen", {"name": "Beispiel Baustoffe", "shop": "trade"}),
        ("Wimpernstudio", {"name": "Glashaus", "shop": "florist"}),
        ("Autolackierer", {"name": "Black Label", "shop": "clothes"}),
        ("Schachverein", {"name": "SV Fischach", "club": "sport"}),
        ("Gemüseladen", {"name": "Yobsti", "shop": "ice_cream"}),
        ("Unverpacktladen", {"name": "Klose", "shop": "bakery"}),
        ("Dessousladen", {"name": "Schmieder", "shop": "shoes"}),
        ("Waldorfschule", {"name": "Georg-Kerschensteiner-Schule", "amenity": "school"}),
        ("Hifi-Geschäft", {"name": "Tommy Hilfiger", "shop": "clothes"}),
        ("Schwimmschule", {"name": "Stadtmuseum Bad Beispiel", "tourism": "museum"}),
        ("Angelladen", {"name": "Beauty Angels", "shop": "beauty"}),
        ("Indoorspielplatz", {"name": "Waldspielpark", "leisure": "park"}),
        # a name that is also a trade
        ("Nagelstudio", {"name": "Nagel Karosserie und Lack", "shop": "car_repair"}),
        ("Steinmetz", {"name": "Buchhandlung Steinmetz", "shop": "books"}),
        ("Weingut", {"name": "Friseursalon Winzer-Beispiel", "shop": "hairdresser"}),
        ("Dessousladen", {"name": "Wäsche König", "shop": "laundry"}),
        # a value of the map inside another one
        ("Kneipe", {"name": "Bücherschrank", "amenity": "public_bookcase"}),
        ("Wellness", {"name": "Hackspace", "leisure": "hackerspace"}),
        ("Werkzeugverleih", {"name": "Lagerboxen", "shop": "storage_rental"}),
        ("Fotograf", {"name": "Sonnenstrom", "shop": "photovoltaic"}),
        ("Psychiater", {"name": "Praxis", "amenity": "doctors", "healthcare:speciality": "child_psychiatry"}),
    ],
)
def test_no_kind_is_found_inside_another_word(kind, tags):
    assert not Area([("node", 1, 50.0, 8.0, json.dumps(tags))]).of([kind])


@pytest.mark.parametrize(
    ("kind", "tags"),
    [
        ("Urologe", {"name": "Dr. Beispiel", "amenity": "doctors", "healthcare:speciality": "surgery;urology"}),
        ("Urologe", {"name": "Urologische Praxis", "amenity": "doctors"}),
        ("Ruderclub", {"name": "Beispielstädter Rudergesellschaft", "club": "sport"}),
        ("Eishalle", {"name": "Kunsteisbahn", "leisure": "sports_centre"}),
        ("Tanzschule", {"name": "ADTV-Tanzschule Beispiel", "leisure": "sports_centre"}),
        ("Kneipe", {"name": "Zum Eck", "amenity": "pub"}),
        ("Schreiner", {"name": "Beispiel", "craft": "joiner;carpenter"}),
        ("Hifi-Geschäft", {"name": "Hi-Fi Beispiel", "shop": "electronics"}),
        ("Steinmetz", {"name": "Steinmetz- und Bildhauermeister Beispiel", "office": "company"}),
        ("Nagelstudio", {"name": "Nageldesign Beispiel", "shop": "beauty"}),
        ("Konditorei", {"name": "Konditorei Beispiel", "shop": "confectionery"}),
        ("Förderschule", {"name": "Schule mit dem Förderschwerpunkt Lernen", "amenity": "school"}),
    ],
)
def test_and_the_real_ones_still_are(kind, tags):
    assert Area([("node", 1, 50.0, 8.0, json.dumps(tags))]).of([kind])


@pytest.mark.parametrize(
    ("text", "goal", "kind", "must", "soft"),
    [
        ("Wasserhahn tropft Mainz", "handwerker-finden--klempner", "Klempner", [], ["Wasserhahn"]),
        ("Heizung ausgefallen Mainz", "handwerker-finden--heizung", "Heizungsbau", [], ["Notdienst"]),
        ("Klo läuft über Mainz", "handwerker-finden--klempner", "Klempner", [], ["Klo", "Notdienst"]),
        ("Vermieter zahlt Kaution nicht zurück Mainz", "anwalt-finden--mietrecht", "Anwalt", ["Mietrecht"], ["Vermieter", "Kaution"]),
        ("Wespennest entfernen Mainz", "handwerker-finden", "Schädlingsbekämpfung", [], []),
        ("Keller unter Wasser Mainz", "handwerker-finden", "Bautrocknung", [], ["Notdienst"]),
        ("Kind hat Fieber Mainz", "praxis-finden--facharzt", "Kinderarzt", [], []),
        ("Blut spenden Mainz", "praxis-finden--facharzt", "Blutspende", [], []),
        ("Zug verpasst, brauche ein Hotel mit Frühstück in Mainz", "reise-planen--unterkunft", "Hotel", ["Frühstück"], ["Zug"]),
        ("Dachfenster tauschen in Mainz", "handwerker-finden--dachdecker", "Dachdecker", ["Dachfenster"], []),  # no trouble told, so it counts
    ],
)
def test_whoever_tells_a_trouble_sets_no_conditions(text, goal, kind, must, soft):
    """Of all plumbers only those were shown who write about water taps, and no heating engineer writes "ausgefallen"."""
    found = micro_goal(text, find_goals(text)[0].id)
    p = instant_profile(text, "inquiry", found)
    assert found == f"firms-person-{goal}" and p.industries == [kind] and p.must_have == must
    assert set(soft) <= set(p.nice_to_have)


def test_a_pizza_delivery_is_no_place_for_live_music():
    named = [r for r in EXACT["musikclub"].rules if '"name"' in r]
    assert not any(matches(r, {"name": "Pizza Hut Delivery", "amenity": "fast_food"}) for r in named)
    assert any(matches(r, {"name": "Live am Markt", "amenity": "bar"}) for r in named)


@pytest.mark.parametrize(
    ("goal", "text", "must", "nice"),
    [
        ("firms-person-stelle-finden--teilzeit", "Buchhalterin Teilzeit in Kassel, gern Homeoffice", [], ["Homeoffice"]),
        ("firms-person-stelle-finden", "Ich bin Pflegefachkraft und suche eine Stelle in Mainz, ohne Nachtdienst", ["Ohne Nachtdienst"], []),
        ("firms-person-etwas-anfertigen-lassen--schmuck", "Trauringe selbst schmieden in Nürnberg", ["selbst schmieden", "Trauringe"], []),
        ("firms-company-lieferanten-finden--regionale-erzeuger", "Bio Eier vom Hof bei Regensburg", ["Bio", "Eier"], []),
        ("firms-person-ausflug-planen--mit-kindern", "Streichelzoo in Kassel", ["Streichelzoo"], []),
        ("firms-person-haus-planen--energieberatung", "Energieausweis für Altbau in Hildesheim", ["Energieausweis", "Altbau"], []),
        ("firms-person-entruempeln-und-entsorgen--wertstoffe-abgeben", "Alte Farbe entsorgen in Erlangen", [], ["Farbe"]),
        ("firms-person-verlag-oder-buehne-finden--auftritt", "Unsere Jazzband sucht Auftritte in Leipzig", [], ["Jazz"]),
        ("firms-company-an-schulen-und-kommunen-verkaufen--schulen-und-kitas", "Hochbeete für Grundschulen in Göttingen", [], ["Grundschule"]),
        ("firms-group-raum-finden--regelmaessiges-treffen", "Probenraum für Chor in Fulda", ["Probenraum"], ["Chor"]),  # the house need not name it
        ("firms-group-raum-finden", "Raum mit Klavier für unseren Chor in Fulda", ["Klavier"], []),
        ("firms-person-ort-fuer-eine-feier--geburtstag", "Ich suche einen Raum für meinen Geburtstag in Bonn", [], []),
        ("firms-person-abschlussarbeit-in-einer-firma--it-und-daten", "Masterarbeit über Robotik in Darmstadt", [], ["Robotik"]),
        ("firms-person-verlag-oder-buehne-finden--verlag", "Ich habe einen Roman geschrieben, Lübeck", [], ["Roman"]),
    ],
)
def test_wishes_that_got_lost(goal, text, must, nice):
    mode = "job_application" if "stelle" in goal or "abschlussarbeit" in goal else "sales" if "verkaufen" in goal else "inquiry"
    p = instant_profile(text, mode, goal)
    assert p.must_have == must and p.own_wishes()[: len(nice)] == nice


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        ("Halle für Volleyball in Köln", ["Schule", "Sporthalle", "Fitnessstudio"]),  # and no volleyball club, which looks for one itself
        ("Unsere Theatergruppe in Fulda sucht einen Raum für dienstags von 19 bis 21 Uhr.", ["Gemeindezentrum", "Kulturzentrum", "Kirche"]),
        ("Raum für Krabbelgruppe in Kassel", ["Gemeindezentrum", "Bibliothek", "Kirche"]),
        ("Kirche für ein Konzert in Jena", ["Kirche"]),
        ("Proberaum für Band in Leipzig", ["Proberaum", "Gemeindezentrum", "Bibliothek", "Kirche"]),
    ],
)
def test_a_room_and_what_it_is_for(text, kinds):
    goal = micro_goal(text, "firms-group-raum-finden")
    assert instant_profile(text, "inquiry", goal).industries == kinds


def test_a_time_of_day_needs_no_clockmaker():
    assert kinds_in("dienstags von 19 bis 21 uhr") == () and [k for k, *_ in kinds_in("meine uhr geht nach")] == ["Uhrmacher"]


def test_no_goal_searches_without_a_kind_of_place():
    """'Pilotkunden finden' had none, asked the language model for ten seconds and then searched for firms of the kind 'alle'."""
    for c in TREE:
        if c.mode != "audience" and (c.mode != "job_application" or c.from_map) and not c.sources and not defaults(c.id, c.mode):
            assert any(q.how == "kind" for q in questions_of(c.id)), c.id
    p = instant_profile("Wir haben eine Software gebaut und suchen Betriebe in Köln, die sie testen", "sales", "firms-company-pilotkunden-finden")
    assert p.industries == [] and p.regions == ["Köln"] and missing_fields(p) == ["industries"]


@pytest.mark.parametrize(
    ("text", "anywhere"),
    [
        ("Buchhalterin Teilzeit in Kassel, gern Homeoffice", False),
        ("Buchhalterin in Kassel oder komplett remote", True),
        ("Buchhalterin, nur Homeoffice, in Kassel", True),
        ("Buchhalterin im Homeoffice", True),
        ("Buchhalterin in Kassel", False),
    ],
)
def test_a_job_in_kassel_is_in_kassel(text, anywhere):
    p = instant_profile(text, "job_application", "firms-person-stelle-finden")
    assert p.remote_ok == anywhere
    posting = Candidate(name="A", source="arbeitsagentur", source_url="u", title="Buchhalterin (m/w/d)", match="exact")
    here, there = (posting.model_copy(update={"city": c, "raw": {"remote": True}}) for c in ("Kassel, Hessen", "Düsseldorf"))
    if p.regions:
        assert check_fit(p, here, "Homeoffice möglich", None).value > check_fit(p, there, "Homeoffice möglich", None).value


def test_a_name_can_say_what_kind_of_place_it_is():
    from reachpilot.facts import on_map

    park, outside = ({"name": n, "leisure": "playground"} for n in ("Beispiel Play Indoor-Spielpark", "Spielpark am See"))
    assert on_map("Indoorspielplatz", park) == park["name"] and on_map("Indoorspielplatz", outside) == ""
    assert on_map("Kegelbahn", {"name": "Zur Kegelbahn", "amenity": "restaurant"}) == "Zur Kegelbahn"
    assert on_map("Klaviertransport", {"name": "Das Pianohaus", "shop": "musical_instrument"}) == ""
    assert instant_profile("Reihenhaus verkaufen in Celle", "inquiry", "firms-person-haus-oder-wohnung-verkaufen").must_have == []


def test_what_somebody_makes_or_plays():
    assert own_things("Ich male Aquarelle und suche Cafés, die sie zeigen") == ["Aquarelle"]
    assert own_things("Unsere Jazzband sucht Auftritte") == ["Jazz"]
    assert own_things("Ich imkere und suche Läden für meinen Honig") == ["Honig"] and own_things("Cafés in Weimar") == []


def test_night_shifts_in_a_posting():
    assert known_of("Ohne Nachtdienst", "Zuschläge für Nachtdienste und Feiertage", {})["verdict"] == "no"
    without = known_of("Ohne Nachtdienst", "Geregelte Zeiten, kein Nachtdienst.", {})
    assert without == {"verdict": "yes", "evidence": "Geregelte Zeiten, kein Nachtdienst"}
    assert known_of("Ohne Nachtdienst", "Wir sind ein nettes Team", {}) is None


def _place(name: str, km: float, **more) -> Candidate:
    return Candidate(name=name, source="openstreetmap", source_url=name, match="exact", distance_km=km, website="https://x.example", **more)


def test_near_before_far_and_named_often_before_named_once():
    p = TargetProfile(mode="inquiry", offer_summary="Museum", industries=["Museum"], must_have=["Eisenbahn"])
    once, often = "Zu sehen ist auch eine Eisenbahn.", "Eisenbahn\nAlles über die Eisenbahn\nEisenbahnen\nDie Eisenbahn im Wandel\nEisenbahn heute"
    value = {(text, km): check_fit(p, _place("Haus", km), text, None).value for text in (once, often) for km in (1, 8, 41)}
    assert value[often, 1] > value[often, 8] > value[often, 41] and value[once, 1] > value[once, 41]
    assert value[often, 1] > value[once, 1]
    on_the_map = check_fit(p, _place("Haus", 1, raw={"museum": "railway"}), once, None).value
    assert on_the_map > value[once, 1]


def test_the_users_own_wish_is_a_bonus_and_no_condition():
    p = TargetProfile(mode="inquiry", offer_summary="Restaurant, am liebsten vegane Küche", industries=["Restaurant"], nice_to_have=["vegane Küche"])
    has, has_not = (check_fit(p, _place("Lokal", 1), text, None) for text in ("Viele vegane Gerichte", "Schnitzel und Braten"))
    assert has.bonus > 0 and [n["text"] for n in has.nice] == ["vegane Küche"]
    assert has_not.bonus == 0 and not has_not.rejected and has_not.value == has.value


def test_a_bar_without_a_website_is_a_bar_all_the_same(tmp_path):
    rows = [("node", 1, 51.5, 7.46, {"name": "Nah", "amenity": "hookah_lounge"})]
    rows += [("node", n, 51.5 + n / 20, 7.46, {"name": f"Shisha {n}", "amenity": "hookah_lounge"}) for n in range(2, 6)]
    write(tmp_path / "bars.db", rows, [("Dortmund", 51.5, 7.46, 590_000)])
    services = make_services(Settings(data_dir=str(tmp_path), demo=False))
    services.sources["openstreetmap"], services.llm = OwnMap(tmp_path / "bars.db"), None
    p = TargetProfile(mode="inquiry", offer_summary="Shisha Bar", industries=["Shisha-Bar"], regions=["Dortmund"], radius_km=25)
    with Session(init_db(f"sqlite:///{tmp_path}/x.db")) as s:
        camp = Campaign(mode="inquiry", description="Shisha Bar Dortmund", profile_json=p.model_dump_json(), status="running")
        s.add(camp)
        s.commit()
        run_campaign(s, camp.id, services)
        score = {o.name: x.value for o, x in s.exec(select(Organisation, Score).join(Score, Score.organisation_id == Organisation.id))}
    assert max(score, key=score.get) == "Nah" and score["Nah"] > 0.6 and score["Shisha 2"] > score["Shisha 5"]


def test_what_would_only_be_nice_narrows_no_kinds(tmp_path):
    """The goal wishes for "regional" partners by itself, and only cafés with regional food were left."""
    rows = [("node", n, 50.0 + n / 500, 8.27, {"name": f"Cafe {n}", "amenity": "cafe"}) for n in range(1, 9)]
    rows.append(("node", 9, 50.02, 8.27, {"name": "Cafe 9", "amenity": "cafe", "cuisine": "regional"}))
    write(tmp_path / "cafes.db", rows, [("Mainz", 50.0, 8.27, 200_000)])
    services = make_services(Settings(data_dir=str(tmp_path), demo=False))
    services.sources["openstreetmap"], services.llm = OwnMap(tmp_path / "cafes.db"), None
    goal = "firms-company-mit-firmen-in-der-nachbarschaft-arbeiten"
    p = TargetProfile(mode="inquiry", concept=goal, offer_summary="Nachbarn", industries=["Cafe"], nice_to_have=["regional"], regions=["Mainz"])
    with Session(init_db(f"sqlite:///{tmp_path}/x.db")) as s:
        camp = Campaign(mode="inquiry", concept=goal, description="Nachbarn in Mainz", profile_json=p.model_dump_json(), status="running")
        s.add(camp)
        s.commit()
        run_campaign(s, camp.id, services)
        assert TargetProfile.model_validate_json(camp.profile_json).industries == ["Cafe"]
        assert len(s.exec(select(Organisation)).all()) == 9


def test_the_page_shows_the_users_own_wish_with_its_proof(tmp_path):
    app = create_app(Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    with TestClient(app) as client, Session(app.state.engine) as s:
        p = TargetProfile(mode="inquiry", offer_summary="Lokal", industries=["Restaurant"], regions=["Mainz"], nice_to_have=["vegane Küche"])
        camp = Campaign(mode="inquiry", description="Lokal", profile_json=p.model_dump_json(), status="ready")
        s.add(camp)
        s.commit()
        org = Organisation(campaign_id=camp.id, name="Lokal", source="openstreetmap", source_url="u", raw_json="{}", dedupe_key="l", name_key="l")
        s.add(org)
        s.commit()
        fit = {"value": 0.5, "criteria": [], "nice": [{"text": "vegane Küche", "verdict": "yes", "evidence": "Viele vegane Gerichte"}]}
        s.add_all([Score(organisation_id=org.id, value=0.9), FitResult(organisation_id=org.id, data_json=json.dumps(fit))])
        s.commit()
        page, match = client.get(f"/campaigns/{camp.id}").text, client.get(f"/orgs/{org.id}").text
        assert 'class="tag wish"' in page and "vegane Küche <b>1</b>" in page and "Viele vegane Gerichte" in page and "Viele vegane Gerichte" in match


def test_an_address_that_does_not_answer_is_tried_in_its_other_spellings():
    import httpx
    import respx

    from reachpilot.web.fetcher import Fetcher, first_page, start_url

    assert start_url("https://a.example/;https://b.example/") == "https://a.example/"
    assert start_url("https://a.example oder www.b.example") == "https://a.example/" and start_url(None) == "" == start_url(" ")
    with respx.mock(assert_all_called=False) as web:
        web.get(url__regex=r"https://(www\.)?alt\.example/.*").mock(side_effect=httpx.ConnectError("certificate of somebody else"))
        web.get("http://alt.example/robots.txt").respond(404)
        web.get("http://alt.example/").respond(200, html="<p>Kanzlei für Markenrecht</p>")
        web.get(url__regex=r"https://zu\.example/.*").respond(403)
        fetcher = Fetcher(httpx.Client(), "test", delay_s=0)
        assert "Markenrecht" in first_page("https://alt.example/", fetcher).text
        assert first_page("https://zu.example/", fetcher).reason == "HTTP 403"  # whoever says no is not asked in another way


def test_an_old_search_makes_way_for_the_right_matches(tmp_path):
    from reachpilot.again import is_outdated, refresh
    from reachpilot.models import Feedback, Message
    from reachpilot.profile import READING

    app = create_app(Settings(_env_file=None, demo=True, db_url=f"sqlite:///{tmp_path}/a.db", data_dir=str(tmp_path)))
    concept = "firms-person-tisch-reservieren--restaurant"
    old = TargetProfile(mode="inquiry", offer_summary="x", concept=concept, industries=["Restaurant"], regions=["Mainz"], radius_km=7)
    with TestClient(app) as client, Session(app.state.engine) as s:
        camp = Campaign(mode="inquiry", concept=concept, description="persiches Resturant", profile_json=old.model_dump_json(), status="ready")
        s.add(camp)
        s.commit()
        for name in ("Schnitzelhaus", "Pizzeria", "Mit Daumen", "Mit Brief"):
            org = Organisation(campaign_id=camp.id, name=name, source="openstreetmap", source_url=name, dedupe_key=name, name_key=name)
            s.add(org)
            s.commit()
            s.add(Score(organisation_id=org.id, value=0.9))
            s.add_all([Feedback(organisation_id=org.id, label=1)] if name == "Mit Daumen" else [])
            s.add(Message(organisation_id=org.id, channel="email", body="Hallo", edited=name == "Mit Brief"))
        s.commit()
        assert "Diese Suche ist älter" in client.get(f"/campaigns/{camp.id}").text
        assert refresh(s, camp.id, {}) == 2 and refresh(s, camp.id, {}) == 0
        s.refresh(camp)
        new = json.loads(camp.profile_json)
        assert new["industries"] == ["Persisches Restaurant"] and new["regions"] == ["Mainz"] and new["radius_km"] == 7 and new["reading"] == READING
        assert {o.name for o in s.exec(select(Organisation))} == {"Mit Daumen", "Mit Brief"} and len(s.exec(select(Score)).all()) == 2
        assert "Diese Suche ist älter" not in client.get(f"/campaigns/{camp.id}").text
        assert not is_outdated({"who": "ein Plan"}) and not is_outdated({}) and is_outdated({"offer_summary": "x"})


def test_what_was_typed_into_the_form_stays_when_a_search_is_read_again():
    from reachpilot.again import read_again

    concept = "firms-person-tisch-reservieren--restaurant"
    camp = Campaign(mode="inquiry", concept=concept, description="Restaurant mit Terrasse in Mainz")
    old = TargetProfile(mode="inquiry", offer_summary="x", concept=concept, industries=["Biergarten"], regions=["Bingen"])
    new = read_again(camp, old.model_copy(update={"must_have": ["Terrasse", "Livemusik"]}), {})
    assert new.industries == ["Biergarten"] and new.must_have == ["Terrasse", "Livemusik"] and new.regions == ["Bingen"]


@pytest.mark.parametrize(
    ("hobby", "proof", "none"),
    [
        ("Wandern", "Wanderverein Harz", "Beratung für Einwanderung"),
        ("Tennis", "Tennisclub im Park", "Tischtennis ab 18 Uhr"),
        ("Kultur", "Verein für Kultur und Musik", "eine offene Unternehmenskultur"),
        ("IT", "Schulungen für IT und Technik", "It's all about you"),
        ("Laufen", "Lauftreff am Main", "Die Anmeldung ist laufend möglich"),
        ("Tanzen", "Tanzschule am Markt", "Umgang mit Substanzen"),
        ("Chor", "Männerchor 1890", "Choreografie und Ballett"),
        ("Singen", "Offenes Singen für alle", "Bad Kissingen"),
        ("Angeln", "Angelverein Fulda", "Beschläge und Türangeln"),
        ("Nähen", "Nähcafé am Dienstag", "in der Nähe des Bahnhofs"),
        ("Reiten", "Reitverein Kassel", "auf den nächsten Seiten"),
        ("Meisterbetrieb", "Buntwerk, Maler- und Lackierermeister", "Gespräch mit dem Bürgermeister"),
        ("unverbindliches Angebot", "Rufen Sie uns kostenlos und unverbindlich an", "Unverbindliche Preisempfehlung"),
    ],
)
def test_a_club_or_a_course_answers_a_hobby(hobby, proof, none):
    assert told(hobby, proof) and not told(hobby, none)


def test_a_specialist_for_the_field_that_is_needed():
    """Somebody with a criminal case pressed "Fachanwalt" and was shown "Ihre Fachanwaltskanzlei für Erbrecht" as proof."""
    p = TargetProfile(mode="inquiry", offer_summary="Anwalt", industries=["Anwalt"], must_have=["Strafrecht", "Fachanwalt"], regions=["Ulm"])
    assert p.criteria() == ["Strafrecht", "Fachanwalt für Strafrecht"]
    lawyer = Candidate(name="Kanzlei Beispiel", source="openstreetmap", source_url="x", raw={"office": "lawyer"})

    def proof(page):
        return [c["verdict"] for c in check_fit(p, lawyer, page, None).criteria]

    assert proof("Strafrecht und Erbrecht\nIhre Fachanwaltskanzlei für Erbrecht") == ["yes", "unknown"]
    assert proof("Fachanwältin für Straf- und Verkehrsrecht, Strafrecht seit 1998") == ["yes", "yes"]
    both = p.model_copy(update={"must_have": ["Mietrecht", "Erbrecht", "Fachanwalt"]})  # for which of the two?
    assert both.criteria() == ["Mietrecht", "Erbrecht", "Fachanwalt"]
