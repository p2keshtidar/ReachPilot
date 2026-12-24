"""English versions of the short sentences the app writes itself: reasons, progress and history.

They are stored in German. Quotes, names and the user's own words stay as they are: a translated quote would be no quote."""

import re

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
    "Keine Einwilligung – Werbung per E-Mail ist ohne vorherige Einwilligung nach § 7 UWG unzulässig, auch an Firmen. "
    "Dasselbe gilt für Nachrichten über LinkedIn oder Xing. Schick einen Brief, oder markiere eine Einwilligung.": "No consent: in Germany, "
    "advertising by email needs prior consent (section 7 UWG), also to companies. The same goes for messages on LinkedIn or Xing. "
    "Send a letter, or mark a consent.",
    "Sammelfreigabe gibt es nur für Bewerbungen. Bei Akquise wird jede Nachricht einzeln freigegeben.": "Only applications can be approved together. "
    "For sales, every message is approved on its own.",
    "Diesen Treffer gibt es nicht mehr.": "This match no longer exists.",
    "Eine Sicherung gibt es nur für eine SQLite-Datei.": "A backup is only available for an SQLite file.",
    "Es gibt noch keinen Brief mit vollständiger Adresse.": "There is no letter with a complete address yet.",
    "Für diesen Treffer gibt es noch keinen Text.": "There is no text for this match yet.",
    "Kampagne nicht gefunden": "Search not found",
    "Wähle zwei bis vier Treffer zum Vergleichen aus.": "Choose two to four matches to compare.",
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
    (r"Nicht überprüfbar: kein lesbarer Text gefunden", "Could not be checked: no readable text found"),
    (r"In deiner Region", "In your region"),
    (r"Außerhalb deiner Region", "Outside your region"),
    (r"Sucht aktuell Personal", "Is hiring at the moment"),
    (r"Kontaktadresse vorhanden", "Contact address available"),
    (r"Enthält ein Ausschluss-Stichwort", "Contains one of your exclusions"),
    (r"Inhaltlich ähnlich zu deinem Angebot \((.*)\)", r"Similar to what you describe (\1)"),
    (r"(\d+ ?%) deiner Stichwörter gefunden", r"\1 of your search words found"),
    (r"Arbeitszeit laut Jobbörse: (.*)", r"Working time given on the job board: \1"),
    (r"Platz für (?:mindestens )?(\d+) Personen", r"Room for \1 people"),
    (r"Keine Online-Reservierung vorhanden", "No online booking yet"),
    # progress
    (r"Fertig", "Done"),
    (r"Abgebrochen: (.*)", r"Stopped: \1"),
    (r"Zielprofil: (.*)", r"Goal: \1"),
    (r"arbeitsagentur: (\d+) Treffer", r"Job board: \1 hits"),
    (r"openstreetmap: (\d+) Treffer", r"OpenStreetMap: \1 hits"),
    (r"([\w-]+): (\d+) Treffer", r"\1: \2 hits"),
    (r"([\w-]+): Fehler \((.*)\)", r"\1: error (\2)"),
    (r"(\d+) Treffer durch deine Ausschlüsse entfernt", r"\1 hits removed because of your exclusions"),
    (r"Ich überfliege die Startseiten und suche nach dem, was dir wichtig ist", "Skimming the start pages for what matters to you"),
    (r"(\d+) Startseiten überflogen, (\d+) davon nennen, was du brauchst", r"\1 start pages skimmed, \2 of them name what you need"),
    (r"(\d+) neue Organisationen", r"\1 new organisations"),
    (r"Vorauswahl: die (\d+) besten von (\d+) werden genau geprüft", r"Shortlist: the best \1 of \2 are checked in detail"),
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
    (r"Alle Texte sind fertig", "All texts are ready"),
    # what went wrong
    (r"Keine Website bekannt", "No website known"),
    (r"(.*)robots\.txt verbietet den Abruf", r"\1robots.txt does not allow reading it"),
    (r"(.*)nicht erreichbar \((.*)\)", r"\1not reachable (\2)"),
    (r"Auswertung fehlgeschlagen: (.*)", r"Reading failed: \1"),
    (r"Nachricht konnte nicht geschrieben werden: (.*)", r"The message could not be written: \1"),
    # history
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
            found = m.expand(english)
            rest = re.fullmatch(r"(Not met: |Excluded: |Stopped: |The message could not be written: )(.+)", found)
            return rest[1] + _line(rest[2]) if rest else found
    return line


def in_english(text: str | None) -> str:
    return "\n".join(_line(x) for x in (text or "").split("\n"))


def speaker(lang: str):
    """For the templates: own(text) gives the app's own sentences in the language of the page."""
    return in_english if lang == "en" else lambda text: text or ""
