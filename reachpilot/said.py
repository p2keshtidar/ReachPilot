"""English versions of the short sentences the app writes itself: reasons, progress and history.

They are stored in German. Quotes, names and the user's own words stay as they are: a translated quote would be no quote."""

import re
from calendar import month_name

from reachpilot.choices import shown
from reachpilot.desk import MONTHS, STATE_NAMES
from reachpilot.facts import in_english as fact_in_english
from reachpilot.i18n import STRINGS
from reachpilot.times import DAY_NAMES, SHAPE
from reachpilot.times import in_english as time_in_english

KINDS = {
    "Vollzeit": "full time",
    "Teilzeit": "part time",
    "Minijob": "mini job",
    "Werkstudent": "working student",
    "Praktikum": "internship",
    "Ausbildung": "apprenticeship",
}
_CALLS = {
    "Angerufen: interessiert": "Called: interested",
    "Angerufen: kein Interesse": "Called: not interested",
    "Angerufen: später": "Called: later",
    "Nicht erreicht": "Not reached",
}
_FIXED = {
    "Die Sprachpakete lädt nur die Person, die ReachPilot betreibt.": "Only the person who runs ReachPilot can load the voice packs.",
    "Bitte logge dich ein.": "Please log in.",
    "Das ist keine gültige E-Mail-Adresse.": "This is not a valid email address.",
    "Das Passwort braucht mindestens 10 Zeichen.": "The password needs at least 10 characters.",
    "Das Passwort ist zu lang.": "The password is too long.",
    "Dieses Passwort ist leicht zu erraten. Nimm zum Beispiel vier Wörter, die nichts miteinander zu tun haben.": "This password is easy to guess. "
    "Take four words, for example, that have nothing to do with each other.",
    "Zu viele Versuche. Bitte warte 15 Minuten.": "Too many tries. Please wait 15 minutes.",
    "Bitte gib deinen Namen an.": "Please enter your name.",
    "Von hier wurden gerade viele Konten angelegt. Bitte versuch es später noch einmal.": "Many accounts were just created from here. Please try "
    "again later.",
    "Zu dieser E-Mail-Adresse gibt es schon ein Konto. Du kannst dich einloggen.": "There is already an account for this email address. You can log "
    "in.",
    "E-Mail-Adresse oder Passwort stimmt nicht.": "The email address or the password is wrong.",
    "E-Mail-Adresse oder Wiederherstellungs-Code stimmt nicht.": "The email address or the recovery code is wrong.",
    "Hier lassen sich gerade keine neuen Konten anlegen.": "New accounts cannot be created here at the moment.",
    "Das erste Konto gehört zur Datenbank dieses Computers und lässt sich hier nicht löschen.": "The first account belongs to the database of this "
    "computer and cannot be deleted here.",
    "Bei dir warten schon viele Suchen. Bitte warte, bis sie fertig sind.": "You already have many searches waiting. Please wait until they are "
    "done.",
    "Deine Unterlagen sind zusammen zu groß. Lösche zuerst eine Datei.": "Your documents are too large together. Delete a file first.",
    "Diese Datei ist ausgepackt zu groß.": "This file is too large once unpacked.",
    "Keine Einwilligung – Werbung per E-Mail ist ohne vorherige Einwilligung nach § 7 UWG unzulässig, auch an Firmen. "
    "Dasselbe gilt für Nachrichten über LinkedIn oder Xing. Schick einen Brief, oder markiere eine Einwilligung.": "No consent: in Germany, "
    "advertising by email needs prior consent (section 7 UWG), also to companies. The same goes for messages on LinkedIn or Xing. "
    "Send a letter, or mark a consent.",
    "Sammelfreigabe gibt es nur für Bewerbungen. Bei Akquise wird jede Nachricht einzeln freigegeben.": "Only applications can be approved together. "
    "For sales, every message is approved on its own.",
    "Diesen Treffer gibt es nicht mehr.": "This match no longer exists.",
    "Für eigene Funde schreibt die KI keine Texte.": "The AI writes no texts for finds of your own.",
    "Diese Suche gibt es nicht mehr.": "This search no longer exists.",
    "Diesen Fund hast du schon eingetragen. Er steht unter „Deine Funde“.": "You have entered this find already. It is listed under “Your finds”.",
    "Löschen lassen sich nur Funde, die du selbst eingetragen hast.": "Only finds you entered yourself can be deleted.",
    "Das ist kein Link. Kopiere die ganze Adresse aus der Zeile oben im Browser.": "This is not a link. Copy the whole address from "
    "the bar at the top of the browser.",
    "In der ZIP-Datei fehlt Connections.csv. Wähle beim Export von LinkedIn „Kontakte“ aus.": "The ZIP file contains no Connections.csv. Choose "
    "“Connections” when you export from LinkedIn.",
    "Die Datei ist zu groß.": "The file is too large.",
    "Diese ZIP-Datei lässt sich nicht öffnen.": "This ZIP file cannot be opened.",
    "Das ist nicht die Kontaktliste von LinkedIn. Sie heißt Connections.csv und hat eine Spalte „Company“.": "This is not "
    "the list of contacts from LinkedIn. It is called Connections.csv and has a column “Company”.",
    "In dieser Datei steht kein einziger Kontakt.": "There is not a single contact in this file.",
    "Diesen Weg gibt es nicht.": "There is no such way.",
    "Diese Firma gibt es nicht mehr.": "This company no longer exists.",
    "Schreib auf, was genau gesagt wurde.": "Write down what exactly was said.",
    "Füge den ganzen Beitrag ein, dann findet sich ein Punkt zum Anknüpfen.": "Paste the whole post, then there is a point to pick up.",
    "Für ein Angebot brauchst du zuerst ein Ja. Halte es bei „Um Erlaubnis bitten“ fest, oder schick einen Brief.": "An offer needs a yes first. "
    "Note it down at “Ask for permission”, or send a letter.",
    "Alle offenen Treffer sind schon eingeplant.": "All open matches are planned already.",
    "LinkedIn: eingeplant": "LinkedIn: planned",
    "LinkedIn: Person gefunden": "LinkedIn: person found",
    "LinkedIn: auf einen Beitrag geantwortet": "LinkedIn: answered a post",
    "LinkedIn: Kontaktanfrage geschickt": "LinkedIn: contact request sent",
    "LinkedIn: bedankt und gefragt": "LinkedIn: thanked and asked a question",
    "LinkedIn: um Erlaubnis gebeten": "LinkedIn: asked for permission",
    "LinkedIn: Angebot geschickt": "LinkedIn: offer sent",
    "Ausschluss: großer Konzern": "Excluded: large group",
    "Ausschluss: öffentliche Einrichtung": "Excluded: public body",
    "Eine Sicherung gibt es nur für eine SQLite-Datei.": "A backup is only available for an SQLite file.",
    "Es gibt noch keinen Brief mit vollständiger Adresse.": "There is no letter with a complete address yet.",
    "Für diesen Treffer gibt es noch keinen Text.": "There is no text for this match yet.",
    "Kampagne nicht gefunden": "Search not found",
    "Wähle zwei bis vier Treffer zum Vergleichen aus.": "Choose two to four matches to compare.",
    "Bei dieser Suche kennt die Karte keine Orte für eine Besuchsrunde.": "The map knows no places for a round of visits in this search.",
    "Bei dieser Suche kennt die Karte keine Orte.": "The map knows no places in this search.",
    "Die Karte antwortet gerade nicht.": "The map does not answer right now.",
    "Die Sprachpakete sind nicht installiert.": "The voice packages are not installed.",
    "Hier steht kein Haus, das ich kenne.": "There is no house here that I know.",
    "Sag zuerst etwas.": "Say something first.",
    "In dieser Runde ist kein Halt mehr übrig.": "No stop is left in this round.",
    "Bereits gesendet": "Already sent",
    "Diese Suche wurde schon gestartet.": "This search has already been started.",
    "Die Suche läuft noch. Lösche sie, wenn sie fertig ist.": "The search is still running. Delete it when it is done.",
    "Läuft bereits": "Already running",
    "Beschreibung fehlt": "Description missing",
    "Die Notiz ist leer.": "The note is empty.",
    "Füge zuerst die Antwort ein.": "Paste the reply first.",
    "Kein gültiges Datum": "Not a valid date",
    "Unbekanntes Vorhaben": "Unknown goal",
    "Diesen Weg gehst du selbst: Brief drucken, anrufen oder Formular ausfüllen.": "This is up to you: print the letter, call or fill in the form.",
    "Keine E-Mail-Adresse": "No email address",
    "Nicht freigegeben": "Not approved",
    "E-Mail-Versand ist nicht eingerichtet (SMTP in den Einstellungen).": "Sending email is not set up (SMTP in the settings).",
    "Dafür fehlen Fakten. Trage im Formular ein paar Aussagen ein.": "Facts are missing for this. Enter a few statements in the form.",
    "Der Text ist schon sehr kurz.": "The text is already very short.",
    "Die KI hat keine Themen gefunden. Beschreibe Ziel und Zielgruppe etwas genauer.": "The AI found no topics. "
    "Describe your goal and audience in more detail.",
    "Nach dem Streichen unbelegter Aussagen blieb zu wenig Text übrig.": "Too little text was left after removing unproven statements.",
}
_FIXED |= {german: STRINGS[f"track_{key}"][1] for key, german in STATE_NAMES.items()}  # in the history
_MONTHS = dict(zip(MONTHS, month_name[1:], strict=True))


def _month(german: str) -> str:
    return _MONTHS.get(german, german)


def _way_name(german: str) -> str:
    from reachpilot.ways import ways  # it needs the writer, and that one needs nothing from here

    return next((w.title[1] for w in ways() if w.title[0] == german), german)


def _reported(m: re.Match) -> str:
    more = f", {m[4]} contracts since {_month(m[5])} {m[6]}" if m[4] else ""
    return f"published on {m[1]} {_month(m[2])} {m[3]}{more}"


def _news(m: re.Match) -> str:
    return f"New occasion: {in_english(m[1])}: „{m[2]}“{', ' + in_english(m[3]) if m[3] else ''}"


_RULES = [
    (r"Zu lang für (.*): (\d+) von (\d+) Zeichen\.", r"Too long for \1: \2 of \3 characters."),
    (r"KI-Anbieter nicht erreichbar (.*)", r"AI provider not reachable \1"),
    (r"KI-Anbieter antwortet mit (.*)", r"AI provider answers with \1"),
    (r"Zielprofil fehlgeschlagen: (.*)", r"Goal could not be read: \1"),
    (r"Der Text ist zu lang für (.*)\.", r"The text is too long for \1."),
    (r"Versand fehlgeschlagen: (.*)", r"Sending failed: \1"),
    # reasons
    (r"Aus der Ausschreibung: (.*)", r"From the posting: \1"),
    (r"Auf der Website: (.*)", r"On the website: \1"),
    (r"Schwerpunkt: (.*)", r"Focus: \1"),
    (r"Im Angebot: (.*)", r"Offers: \1"),
    (r"Ausschluss: (.*)", r"Excluded: \1"),
    (r"Nicht erfüllt: (.*)", r"Not met: \1"),
    (r"Nicht belegt: (.*)", r"Not shown: \1"),
    (r"Weiter weg als nötig: In der Nähe gibt es genug", r"Farther away than needed: there are enough nearby"),
    (r"Nicht überprüfbar: kein lesbarer Text gefunden", "Could not be checked: no readable text found"),
    (r"In deiner Region", "In your region"),
    (r"Außerhalb deiner Region", "Outside your region"),
    (r"Sucht aktuell Personal", "Is hiring at the moment"),
    (r"(\d+) Standorte in der Nähe", r"\1 locations nearby"),
    (r"Laut Karte: (.*)", r"According to the map: \1"),
    (r"Kontaktadresse vorhanden", "Contact address available"),
    (r"Enthält ein Ausschluss-Stichwort", "Contains one of your exclusions"),
    (r"Inhaltlich ähnlich zu deinem Angebot \((.*)\)", r"Similar to what you describe (\1)"),
    (r"(\d+ ?%) deiner Stichwörter gefunden", r"\1 of your search words found"),
    (r"Arbeitszeit laut Jobbörse: (.*)", r"Working time given on the job board: \1"),
    (r"Platz für (?:mindestens )?(\d+) Personen", r"Room for \1 people"),
    (r"Keine Online-Reservierung vorhanden", "No online booking yet"),
    (r"Über sich selbst: (.*)", r"About themselves: \1"),
    (r"Aus der Bekanntmachung: (.*)", r"From the notice: \1"),
    (r"Höchstens ([\d.]+) Mitarbeitende", r"At most \1 staff"),
    (r"Weg gegangen: (.*)", lambda m: f"Took this way: {_way_name(m[1])}"),
    # occasions from the open data, see occasions.py
    (r"Öffentlicher Auftrag(?: über ([\d.]+) €)?", lambda m: f"Public contract worth €{m[1].replace('.', ',')}" if m[1] else "Public contract"),
    (r"gemeldet am (\d+)\. (\w+) (\d{4})(?:, (\d+) Aufträge seit (\w+) (\d{4}))?", _reported),
    (r"EU-Forschungsprojekt bis (\w+) (\d{4})", lambda m: f"EU research project until {_month(m[1])} {m[2]}"),
    (r"EU-Forschungsprojekt beendet im (\w+) (\d{4})", lambda m: f"EU research project, ended in {_month(m[1])} {m[2]}"),
    (r"leitet das Projekt", "leads the project"),
    (r"Angebote bis (\d+)\. (\w+) (\d{4})", lambda m: f"Offers wanted by {m[1]} {_month(m[2])} {m[3]}"),
    (r"Angebote gesucht", "Offers wanted"),
    (r"Neuer Anlass: (.*?): „(.*?)“(?:, (.*))?", _news),
    # progress
    (r"Fertig", "Done"),
    (
        r"Der Laptop läuft auf Akku, deshalb feilt die KI nicht an den Texten.*",
        "On battery the AI leaves the texts as they are. They are complete. Plugged in, it improves them with the next search",
    ),
    (r"Wenig in der Nähe, deshalb auch bis (\d+) km gesucht \((\d+) weitere\)", r"Few nearby, so I also looked up to \1 km away (\2 more)"),
    (
        r"Wenig gefunden, deshalb auch gesucht: (?:bis (\d+) km|(.*)) \((\d+) passende Stellen\)",
        lambda m: f"Found little, so I also looked {f'up to {m[1]} km away' if m[1] else f'for: {m[2]}'} ({m[3]} fitting jobs)",
    ),
    (r"(.+): gleiche Website wie (.+)", r"\1: same website as \2"),
    (r"Bekannte Treffer mit neuem Anlass: (\d+)", r"Known matches with a new occasion: \1"),
    (r"vergabe: (\d+) Treffer", r"Public contracts awarded: \1 companies"),
    (r"ausschreibungen: (\d+) Treffer", r"Open calls for offers: \1"),
    (r"cordis: (\d+) Treffer", r"EU research projects: \1 organisations"),
    (r"(\w+): antwortet gerade nicht", r"\1: does not answer at the moment"),
    (
        r"Die amtlichen Daten werden gerade zum ersten Mal geladen. Such in ein paar Minuten noch einmal, dann sind sie dabei",
        "The official data are being loaded for the first time. Search again in a few minutes, then they are included",
    ),
    (r"(\d+) davon passen zum Thema (.*)", r"\1 of them match the topic \2"),
    (r"Keine Website gefunden", "No website found"),
    (r"Zweiter Blick: (\d+) weitere Websites gefunden", r"Second look: \1 more websites found"),
    (r"Abgebrochen: (.*)", r"Stopped: \1"),
    (r"Zielprofil: (.*)", r"Goal: \1"),
    (r"Gesucht wird: (.*)", r"Looking for: \1"),
    (r"Auf der Karte stehen nur wenige\. Ich frage auch: (.*)", r"The map knows only a few. Also asking: \1"),
    (r"In der Nähe zeigt die Karte das nirgends, bis (\d+) km aber (\d+)-mal", r"The map shows it nowhere nearby, but \2 times within \1 km"),
    (r"(.*) steht hier nicht auf der Karte. Wer weiterhilft: (.*)", r"\1 is not on the map here. Who can help: \2"),
    (
        r"Bis (\d+) km gibt es davon kaum etwas, deshalb auch bis (\d+) km gesucht \((\d+) weitere\)",
        r"There is hardly any within \1 km, so I also looked up to \2 km away (\3 more)",
    ),
    (r"Küche laut Karte: (.*)", r"Kitchen according to the map: \1"),
    (rf"((?:Karte|Website): (?:{'|'.join(DAY_NAMES)}|24 Stunden).*)", lambda m: time_in_english(m[1])),
    (f"({SHAPE})", lambda m: time_in_english(m[1])),
    (r"(Karte: .*)", lambda m: fact_in_english(m[1])),
    (r"arbeitsagentur: (\d+) Treffer", r"Job board: \1 hits"),
    (r"arbeitnow: (\d+) Treffer", r"Arbeitnow: \1 hits"),
    (r"openstreetmap: (\d+) Treffer", r"OpenStreetMap: \1 hits"),
    (r"([\w-]+): (\d+) Treffer", r"\1: \2 hits"),
    (r"([\w-]+): Fehler \((.*)\)", r"\1: error (\2)"),
    (r"(\d+) Treffer durch deine Ausschlüsse entfernt", r"\1 hits removed because of your exclusions"),
    (r"Ich überfliege die Startseiten und suche nach dem, was dir wichtig ist", "Skimming the start pages for what matters to you"),
    (r"(\d+) Startseiten überflogen, (\d+) davon nennen, was du brauchst", r"\1 start pages skimmed, \2 of them name what you need"),
    (r"(\d+) neue Organisationen", r"\1 new organisations"),
    (r"Vorauswahl: die (\d+) besten von (\d+) werden genau geprüft", r"Shortlist: the best \1 of \2 are checked in detail"),
    (r"Die (\d+) besten mit Anschrift kommen in den Bericht", r"The best \1 with an address make it into the report"),
    (
        r"Prüfung fertig\. Jetzt schreibt die KI Nachrichten \((\d+)\), die besten Treffer zuerst",
        r"Checked. Now the AI writes \1 messages, best matches first",
    ),
    (
        r"KI-Vorauswahl: (\d+) Titel gelesen, (\d+) passen genau, (\d+) aus anderen Bereichen entfernt",
        r"AI shortlist: \1 titles read, \2 fit exactly, \3 from other fields removed",
    ),
    (r"Neue Suchwörter von der KI: (.*) \((\d+) weitere passende Stellen\)", r"New search words from the AI: \1 (\2 more fitting jobs)"),
    (r"(\d+) Themen gefunden", r"\1 topics found"),
    (r"Ich lese eure Artikel und suche gute Absätze", "Reading your articles and looking for good paragraphs"),
    (r"(\d+) passende Seiten gelesen, (\d+) Absätze taugen für Beiträge", r"\1 matching pages read, \2 paragraphs are good enough for posts"),
    (r"Dein Laptop läuft auf Akku\..*", "Your laptop runs on battery. Plugged in, the local AI is much faster."),
    (
        r"Titel verglichen: (\d+) gelesen, (\d+) passen genau, (\d+) aus anderen Bereichen entfernt",
        r"Titles compared: \1 read, \2 fit exactly, \3 from other fields removed",
    ),
    (r"Prüfung fertig\. Nachrichten \((\d+)\) werden zusammengestellt", r"Checked. Putting \1 messages together"),
    (r"Ergebnisse stehen\. Die KI feilt noch an (\d+) Texten", r"Results are ready. The AI is still improving \1 texts"),
    (
        r"Die Karte antwortet gerade langsam\. Das ist eine Auswahl, eine spätere Suche findet mehr",
        "The map is slow right now. This is a selection, a later search finds more",
    ),
    (r"Die KI ist fertig", "The AI is done"),
    (r"Ergebnisse stehen\. Die KI liest noch (\d+) Websites genauer", r"Results are ready. The AI is still reading \1 websites in detail"),
    # what went wrong
    (r"Keine Website bekannt", "No website known"),
    (r"(.*)robots\.txt verbietet den Abruf", r"\1robots.txt does not allow reading it"),
    (r"(.*)Unter dieser Adresse steht keine Website mehr", r"\1There is no website at this address any more"),
    (r"(.*)Unter dieser Adresse steht gerade keine Website", r"\1There is no website at this address at the moment"),
    (r"(.*)nicht erreichbar \((.*)\)", r"\1not reachable (\2)"),
    (r"Auswertung fehlgeschlagen: (.*)", r"Reading failed: \1"),
    (r"Nachricht konnte nicht geschrieben werden: (.*)", r"The message could not be written: \1"),
    (r"Gerade suchen auch andere\. Vor dir: (\d+)", r"Others are searching too. Ahead of you: \1"),
    # history
    (r"Einwilligung am ([\d.]+) über (\S+): (.*)", r"Consent on \1 via \2: \3"),
    (r"Die Website lässt sich nicht lesen: (.*)", r"The website cannot be read: \1"),
    (r"Möchte nicht mehr kontaktiert werden\. Gesperrt für alle Suchen\.", "Does not want to be contacted again. Blocked for all searches."),
]
_COMPILED = [(re.compile(a), b) for a, b in _RULES]


def _line(line: str) -> str:
    if line in _FIXED:
        return _FIXED[line]
    kind = re.fullmatch(r"(Anstellungsart: |Arbeitszeit laut Jobbörse: )(\w+)", line)
    if kind and kind[2] in KINDS:
        return f"{'Employment type' if kind[1][:2] == 'An' else 'Working time given on the job board'}: {KINDS[kind[2]]}"
    call = next((k for k in _CALLS if line.startswith(k)), None)
    if call:
        return _CALLS[call] + line[len(call) :]
    for pattern, english in _COMPILED:
        if m := pattern.fullmatch(line):
            found = english(m) if callable(english) else m.expand(english)
            rest = re.fullmatch(r"(Not met: |Not shown: |Excluded: |Stopped: |The message could not be written: )(.+)", found)
            return rest[1] + _line(rest[2]) if rest else found
    return shown(line, english=True)


def in_english(text: str | None) -> str:
    return "\n".join(_line(x) for x in (text or "").split("\n"))


def speaker(lang: str):
    """For the templates: own(text) gives the app's own sentences in the language of the page."""
    return in_english if lang == "en" else lambda text: "\n".join(map(shown, (text or "").split("\n")))
