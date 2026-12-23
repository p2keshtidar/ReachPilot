# ReachPilot – Design

Stand: 23.12.2026

## 1. Idee und Warum

ReachPilot hilft jedem, der andere gezielt ansprechen will: Arbeitsuchende (Bewerbung), Vertriebler
(Kaltakquise), Unternehmer (Produkt/Dienstleistung verkaufen) oder jemand mit einer Anfrage
(z. B. Angebot einholen, Kooperation). Der Nutzer beschreibt in eigenen Worten, **was** er anbietet
oder sucht. ReachPilot macht daraus ein Zielprofil, findet passende Organisationen in öffentlichen
Quellen, recherchiert jede einzelne, bewertet sie, schreibt eine persönliche Nachricht und
verschickt sie über einen **erlaubten** Kanal.

Gleichzeitig ist es das KI-Portfolio-Projekt von Pouria Keshtidar (Zielrollen: AI/LLM Engineer,
Data/ML). Es muss deshalb zeigen: Agent mit Werkzeugen, strukturierte LLM-Ausgaben, RAG,
ein selbst trainiertes Ranking-Modell mit messbarer Qualität, umschaltbare Modell-Anbieter,
saubere Architektur, Tests.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Ein Ablauf für alle Nutzergruppen: Beschreiben → Finden → Recherchieren → Bewerten → Schreiben → Freigeben/Senden → Nachverfolgen.
- Modus „Bewerbung“: Stellen der Jobbörse der Bundesagentur für Arbeit; Versand der Bewerbungen nach einmaliger Freigabe der Liste automatisch per E-Mail (SMTP des Nutzers).
- Modus „Akquise/Anfrage“: Organisationen aus OpenStreetMap (Overpass) oder eigener CSV; Ausgabe als Nachrichtenentwürfe, Anrufliste mit Gesprächsleitfaden, Kontaktformular-Text, LinkedIn-Text zum Kopieren. E-Mail-Versand nur an Kontakte, für die der Nutzer „Einwilligung liegt vor“ oder „Bestandskunde“ markiert, jeweils per Klick freigegeben.
- LLM-Anbieter per Konfiguration umschaltbar: Anthropic (Claude), OpenAI, Ollama (lokal) und ein Fake-Anbieter für Tests/Demo.
- Ranking: Embedding-Ähnlichkeit als Start, dazu ein kleines Modell (logistische Regression), das aus Daumen hoch/runter lernt. Evaluations-Skript mit Precision@k auf einem gelabelten Beispiel-Datensatz.
- RAG über die Unterlagen des Nutzers (Lebenslauf, Produktbeschreibung, Preisliste), damit Nachrichten nur belegbare Fakten enthalten.
- Web-Oberfläche, Docker-Start mit einem Befehl, README mit Demo und Messwerten.

**Nicht-Ziele (für Version 1)**
- Keine Benutzerkonten/Mehrmandanten, kein Bezahlsystem, kein Hosting als SaaS. Läuft lokal oder auf einem eigenen Server für einen Nutzer.
- Kein Scraping von LinkedIn, Xing oder anderen Plattformen mit Verbot in den Nutzungsbedingungen.
- Keine automatisierten Telefonanrufe.

**Anti-Ziele (auch wenn es technisch funktioniert, wäre es ein Fehlschlag)**
- Massen-Werbe-E-Mails ohne Einwilligung (§ 7 UWG) – technisch gesperrt, nicht nur per Hinweis.
- Gespeicherte Personendaten ohne Zweck/Herkunft (DSGVO): pro Kontakt wird die Quelle gespeichert; nur öffentlich geschäftliche Kontaktdaten (Impressum, Karriere-Seite, info@/jobs@).
- Erfundene Fakten in Nachrichten: jede Behauptung über den Nutzer muss aus seinen Unterlagen stammen.
- Echte persönliche Daten im öffentlichen Repo.

## 3. Rahmenbedingungen

- Alle externen Quellen liegen hinter Schnittstellen mit Fake-Implementierungen, damit Tests und Demo offline laufen.
- Robots.txt beachten, Rate-Limit pro Domain, eigener User-Agent mit Kontaktadresse.

## 4. Ansätze

| Ansatz | Vorteile | Nachteile |
|---|---|---|
| **A. Python-Monolith: FastAPI + server-gerenderte Oberfläche (Jinja2, etwas JavaScript), SQLite** | Ein Prozess, ein Docker-Image, Python ist Standard im KI-Bereich, schnell gebaut, leicht testbar | Oberfläche weniger „App-artig“ als ein SPA |
| B. FastAPI-Backend + React-SPA | Moderne Oberfläche | Zwei Projekte, Build-Kette, doppelte Zeit |
| C. Streamlit-App | Am schnellsten | Wirkt wie Prototyp, schwer zu testen, schlechte Architektur-Vorzeige |

**Gewählt: A.** Begründung: zeigt Backend- und KI-Architektur am besten pro investierter Stunde,
ein Befehl zum Starten, API bleibt offen für eine spätere React- oder Flutter-Oberfläche.

## 5. Technische Entscheidungen

- Python 3.12+, FastAPI, SQLModel/SQLite, Jinja2 mit eigenem CSS und wenig JavaScript, httpx, pydantic.
- LLM-Schicht: eigenes Interface `LLMProvider` mit `complete(messages, schema)` → validiertes Pydantic-Objekt; Implementierungen Anthropic, OpenAI, Ollama, Fake. Kostenzähler pro Lauf.
- Embeddings: Interface `Embedder`; Implementierungen OpenAI/Ollama und ein offline Hashing-Embedder (für Tests und als Fallback).
- Ranking: Score = Gewichtung aus Embedding-Ähnlichkeit, Regelsignalen (Region, Größe, Stichwörter) und – sobald ≥ 10 Labels – Vorhersage einer logistischen Regression (scikit-learn).
- Recherche: höchstens 4 Seiten pro Organisation, Seiten zu den Kriterien des Nutzers zuerst; Ergebnis mit Quellen-URLs.
- Kriterienprüfung (`agent/fit.py`): Das Modell urteilt pro Kriterium, der Code prüft das Zitat. Eindeutiges (Buchungstools, einzelne Kenntnisse) erkennt der Code selbst, weil ein 8B-Modell es zu oft übersah. Relevanz in Worten statt Zahlen, weil kleine Modelle Zahlen schlecht vergeben.
- Angaben vor der Suche: feste Rückfragen statt vom Modell erzeugter, weil diese oft am Nutzer vorbeigingen.
- Versand: `Channel`-Interface (`email_smtp`, `contact_form` (nur Text), `call_list`, `linkedin_copy`); eine `SendPolicy` prüft pro Nachricht Modus + Rechtsgrundlage, bevor ein Kanal senden darf.
- Projektname „ReachPilot“, Code/Kommentare auf Englisch, Oberfläche auf Deutsch und Englisch.
