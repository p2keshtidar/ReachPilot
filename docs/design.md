# ReachPilot – Design

Stand: 24.12.2026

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

## 6. Entscheidungen seit Version 1

- **Zielbaum statt Betriebsarten.** `catalog.txt` ordnet 157 Ziele und 402 Unterziele nach „wen“, „wer“, Bereich und Ziel. Jedes Ziel nutzt einen von 29 Grundplänen in `concepts.py` und bringt Branchen, Kriterien und Wünsche mit. Neue Ziele brauchen keine Programmierung.
- **Zielsuche mit zwei Modellen.** Aus einem Satz wird ein Ziel. Ein lineares Modell über Wörter und Buchstabengruppen (`intent.py`) antwortet in einer Millisekunde und ist auf ungesehenen Sätzen so gut wie Llama 3.1 8B. Nur wenn es unsicher ist, liest das lokale Sprachmodell mit (`agent/goals.py`). Zusammen trafen sie in der ersten Messung 80 statt 69 % (`docs/eval.md`). Ein kostenpflichtiger Anbieter wird dafür nie gefragt. Dasselbe Verfahren liest Antworten (`replies.py`).
- **Suchaufträge ohne Dienst.** Solange die App läuft, wiederholt `watch.py` markierte Suchen einmal am Tag. Neue Treffer brauchen eine neue Freigabe.
- **Überfliegen vor dem Lesen.** Bei vielen Treffern auf der Karte lädt `agent/skim.py` bis zu 160 Startseiten gleichzeitig und sortiert im Code nach dem, was der Nutzer braucht. Erst danach liest das Sprachmodell. Grund: Die nächstgelegenen Kanzleien in Bonn boten kein Mietrecht an.
- **Brief als Standard für Werbung.** Frühere Fassungen empfahlen LinkedIn-Nachrichten als Ersatz für Werbe-E-Mails. Das war falsch: Laut IHK Region Stuttgart (Merkblatt „Werbung mittels Telefon, Telefax, E-Mail, SMS oder Brief“) gelten sie als elektronische Post und brauchen eine Einwilligung. Auch Anrufe bei Firmen brauchen mindestens eine mutmaßliche Einwilligung. Persönlich adressierte Briefe sind grundsätzlich zulässig, bis der Empfänger widerspricht. `send/policy.py` setzt das um, Widersprüche landen auf einer Sperrliste.
- **Öffnungszeiten nur, wenn sie sicher sind.** Die offene Karte hat dafür eine eigene Sprache. `hours.py` liest einfache Wochen (163 von 175 echten Einträgen). Jahreszeiten, Ferien oder Tage ohne Uhrzeit ergeben keine Aussage. An bundesweiten Feiertagen, Heiligabend und Silvester rät die App zum Anruf, wenn die Karte nichts dazu sagt. Die Seite rechnet selbst nach, damit „Jetzt geöffnet“ auch nach einer Stunde noch stimmt.
- **Besuchsrunde ohne Kartendienst.** `tour.py` geht zuerst immer zum nächsten Halt und verbessert dann die Reihenfolge durch Umdrehen und Verschieben. Eine geschlossene Tür zählt dabei wie 45 Minuten Umweg. Ohne eigenen Wunsch nimmt die App den Tag und die Uhrzeit mit den wenigsten geschlossenen Türen. Strecken sind Luftlinie mal 1,3, das steht auch auf der Seite.
- **Eine Stadt für die ganze App.** Die Szene besteht aus sieben übereinanderliegenden Bildern, die eine Kamera verschieden stark verschiebt. So entsteht Tiefe, ohne dass etwas neu gezeichnet wird. `travel.js` läuft vor dem ersten Bild und legt Tageszeit und Jahreszeit fest. Seitenwechsel nutzen die View Transitions des Browsers, ältere Browser wechseln einfach die Seite. Alles hält an, wenn die Szene nicht zu sehen ist, wenn jemand auf Pause drückt oder im System weniger Bewegung eingestellt hat.
- **Assistent: erst Regeln, dann das kleine Modell, dann das große.** `talk.py` versteht die üblichen Sätze mit Regeln und antwortet sofort. Was keine Regel kennt, ordnet ein kleines Modell zu, das aus `orders.txt` lernt. Erst danach wird das lokale Sprachmodell gefragt, und wenn sein Vorschlag etwas ändern würde, fragt die App nach. Zahlen wie „den dritten“ liest immer eine Regel, nie das Sprachmodell. Den Faden des Gesprächs hält der Browser, der Server merkt sich nichts.
- **Sprache bleibt auf dem Rechner.** Die Spracherkennung vieler Browser schickt Aufnahmen ins Internet. Deshalb hört hier Whisper („small“, etwa 0,6 Sekunden pro Satz ohne Grafikkarte) und spricht Piper. Beides ist freiwillig (`pip install -e ".[voice]"`), schreiben geht immer.
- **Echte Stadt ohne Bibliothek.** `city.py` liest die Kartenkacheln selbst und gibt nur weiter, was gezeichnet wird. Dreiecke rechnet der Browser neben der Seite aus. Die Kacheln bleiben 60 Tage auf der Festplatte. Der Kartendienst erfährt den Ausschnitt, aber weder Suche noch Treffer.
- **Standort-Finder: zwei Fragen statt einer Zauberzahl.** „Lage passt“ und „Noch Platz“ werden getrennt gerechnet und getrennt gezeigt. Die eigene Branche ist nicht Teil der Beschreibung, sonst würde das Modell nur lernen, dass Cafés neben Cafés liegen. Bei Branchen, für die die Umgebung wenig sagt (Kita, Tierarzt), steht das auf der Seite.
- **Gesprächstrainer: gespielt wird mit KI, bewertet mit Regeln.** Lob und Kritik eines kleinen Modells wären erfunden. Deshalb zeigt die Auswertung nur, was im Gespräch steht, mit dem Satz dazu. Der Vorschlag „So klingt es klarer“ streicht Füllwörter per Regel, denn das Sprachmodell verlor dabei Namen und erfand Wünsche.
- **Adressen mit Gegenprobe.** Impressen nennen oft auch die Webagentur. Eine Adresse aus dem Text zählt deshalb nur, wenn die Postleitzahl zur Lage auf der Karte passt.
- **Nachfassen ohne Sprachmodell.** Erinnerungen, Termine, Preise und Antwortvorlagen sind Regeln und von Hand geschriebene Texte. Ein falsches Datum wäre schlimmer als ein schlichter Satz.
- **Umschreiben mit Verbot.** Kürzer, freundlicher oder förmlicher: Das Modell darf nur umformulieren. Fügt es auch im zweiten Versuch etwas hinzu, bleibt der alte Text.
- **Anlass statt Kaltakquise.** Wer Firmen etwas verkaufen will, braucht einen Grund, sich zu melden. Der stand zuerst in Stellenanzeigen. Die Nutzungsbedingungen der Arbeitsagentur verbieten aber seit 10. November 2026, Schnittstellen ohne Erlaubnis zum Sammeln von Daten zu nutzen. Deshalb kommen die Anlässe aus amtlichen offenen Daten: gewonnene Aufträge und Ausschreibungen (Bekanntmachungsservice, CC0) und EU-Forschungsprojekte (CORDIS, CC BY 4.0). `opendata.py` lädt ganze Archive und fragt danach niemanden mehr.
- **Website nur mit Beweis.** Die offenen Daten kennen Name und Ort. `homepage.py` baut wahrscheinliche Adressen und nimmt eine nur an, wenn die Seite Name und Ort nennt. Der volle Firmenname allein genügte im Test nicht: Eine Müller GmbH gibt es oft.
- **Beiträge aus eigenen Artikeln.** Das kleine Modell schrieb über das Angebot einer Firma nur Allgemeines, zum Beispiel „umfassende Beratung“. Viele Firmen haben aber längst gute Artikel. `articles.py` sucht auf ihrer Website die passenden und nimmt Absätze wörtlich, die für sich allein verständlich sind: kein Anfang mit „Deshalb“ oder „Der zweite“, kein Verweis auf eine Tabelle. Dazu kommen kurze Absätze, eine Frage und der Link. Zwei Artikel mit derselben Nachricht ergeben nur einen Beitrag.
- **Aus eigenen Sätzen statt aus dem Modell.** Llama 3.1 schrieb für ein Repair-Café dreimal fast dieselbe Einladung und erfand „gebrochene Gegenstände“. Ab zwei Fakten setzt `frames.py` die Beiträge aus den Sätzen des Nutzers zusammen: jedes Mal ein anderer Fakt vorn, ein Einstieg von Hand, vor Terminen ein Countdown, der am Tag des Beitrags stimmt. Das Modell hilft weiter beim Umschreiben und dort, wo Fakten fehlen.
- **Neuer Anlass, gleicher Treffer.** Gewinnt eine Firma aus einer früheren Suche wieder einen Auftrag, entsteht kein zweiter Eintrag. Der Treffer bekommt den neuen Anlass, behält seinen Verlauf und steht wieder als neu da. Wer abgesagt hat, bleibt in Ruhe, und ein selbst geänderter Text wird nicht ersetzt.
- **Im Namen einer Firma schreibt kein Modell Briefe.** Llama 3.1 erfand dort „jahrelange Erfahrung mit Energiespeichern“. Anlass, Angebot und geprüfte Fakten reichen für einen guten Brief, und die setzt der Code zusammen.
- **LinkedIn ohne LinkedIn.** Die Nutzungsbedingungen verbieten Programme, die Profile lesen oder Aktionen auslösen. `path.py` führt deshalb nur: sechs Schritte, Texte zum Kopieren, eine Ampel mit Begründung. Ein Angebot lässt der Code erst zu, wenn eine Einwilligung mit Wortlaut festgehalten ist. Rechtlich offen bleiben Kontaktanfragen ohne Werbung, das steht so in der Oberfläche.
- **Absender ist auch eine Firma.** `firm.py` liest Anschrift, Angebote und Fakten von einer Website, wörtlich und ohne Sprachmodell. Eine Firma spricht nie aus den privaten Unterlagen des Nutzers. Firmenspezifisches steht nur in der lokalen Datenbank.
- **Zahlen mit Vorsicht.** `numbers.py` nennt erst ab fünf Kontakten je Weg einen Sieger und zeigt immer die Anzahl neben dem Anteil.
- **Notlagen.** Wer auf der Startseite schreibt, dass er nicht mehr leben will oder bedroht wird, sieht Hilfetelefone und keine Ziele. Nach einzelnen Privatpersonen sucht ReachPilot nicht.
- **Eine Stadt, ein Licht, ein Zeichen.** Die Trefferliste und die echte Stadt stehen nebeneinander und zeigen dasselbe: dieselbe Nummer am Haus und in der Liste, Gelb heißt überall „hier schaut die Kamera hin“. Hell und dunkel hängt nicht mehr direkt am System, sondern an der Tageszeit der Szene. Ein dunkles System bedeutet Nacht, und wer die Sonne verschiebt, entscheidet selbst. Das Mausrad über der Stadt gehört der Seite (Zoom mit Strg oder den Knöpfen), sonst bleibt man beim Scrollen hängen.
- **Die Stadt im Satz** wird nur aus der eigenen Postleitzahlentabelle erkannt. Nach außen geht höchstens die Bitte um ein Kartenquadrat, nie der Satz.
- **Wege statt nur Kanäle.** `ways.txt` beschreibt 49 Arten, an jemanden heranzukommen, mit Voraussetzungen (Adresse, Öffnungszeiten, Anlass), Text und Rechtshinweis. `ways.py` zeigt nur, was zum Treffer passt, und setzt nur Bekanntes ein. Eine Zeile, deren Angabe fehlt, fällt weg, und was der Nutzer wissen muss, bleibt in Klammern stehen. Ein Sprachmodell füllt diese Lücken absichtlich nicht, denn es müsste raten.
- **Zielgruppen aus einem Katalog, nicht aus dem Sprachmodell.** Ein Sprachmodell nennt gern „Menschen zwischen 25 und 45“. `audiences.txt` beschreibt 51 Gruppen mit ihren eigenen Worten, und die Bedeutung entscheidet, wer passt. Als Grund wird das Bedürfnis gezeigt, das am nächsten lag. So lässt sich jede Empfehlung nachvollziehen und ergänzen, ohne zu programmieren.
- **Kampagnentexte entstehen zweimal.** Zuerst setzt der Code eine vollständige Fassung aus den Sätzen des Nutzers zusammen, pro Gruppe und Kanal verschieden. Danach darf ein Sprachmodell sie ersetzen, wenn nichts erfunden ist. Llama 3.1 darf das nicht, denn sein Deutsch war schlechter als die zusammengesetzte Fassung.
- **Nur dieser Computer.** Es gibt keinen Login, deshalb prüft `security.py` die Absenderadresse und nicht nur den Host-Header. Docker gibt die Ports nur an 127.0.0.1 weiter.
- **Die Stadt so, wie sie ist.** Straßen, Häuser und Straßennamen kommen aus OpenStreetMap. Rechteckige Häuser bis 19 Meter bekommen ein Satteldach entlang der längeren Seite, denn die Dachform steht selten in den Kacheln. Kennt die Karte eine Höhe nicht, wird sie aus den Nachbarhäusern und der Größe geschätzt. Häuser am Rand einer Kachel gingen früher verloren, jetzt zeichnet sie die Kachel, in der ihre Mitte liegt. Dachform, Dachfarbe, Bäume und Fassaden sind also nachempfunden, Lage und Grundriss sind echt.
- **Mehr Treffer pro Suche.** 40 statt 15 Orte werden gelesen, ein Knopf prüft die nächsten. Viele Branchen sind in OpenStreetMap auf zwei Arten eingetragen, beide werden gefragt. Stellen kommen aus zwei Börsen, bei wenigen Treffern im doppelten Umkreis.
- **Orte aus den Kartenkacheln.** Der öffentliche Kartenserver (Overpass) braucht an manchen Tagen eine Minute oder gibt auf. Dieselben Kacheln, die die Stadt zeichnen, nennen aber fast alle Läden, Büros und Praxen mit Nummer und Name. `tiles.py` liest sie Ring für Ring vom Ort nach außen, `osm.py` holt Website, Telefon und Adresse über die Nummer dazu und merkt sie sich 30 Tage. Bei ausgeschaltetem Server standen so 162 Zahnärzte um Mainz nach 4,4 Sekunden da, mit Server sind es 166. Handwerker fehlen in den Kacheln, für sie bleibt eine Auswahl aus der Adresssuche.
- **Namen zählen nur, wo sie eindeutig sind.** Eine erste Fassung suchte in Firmennamen nach „werbe“ oder „reinigung“ und fand die „Gewerbeaufsicht“ und jede „Vereinigung“. `kinds.py` enthält jetzt Regeln, die mit Stichproben aus 30.000 echten Orten in vier Städten von Hand geprüft sind.
- **Ohne bekannten Ort keine Treffer.** „Frankfurt“ gibt es zweimal. Die zweite Jobbörse kannte den Ort deshalb nicht und ließ den Filter weg: Stellen aus London und Sydney standen in der Liste. Jetzt fragt sie die Karte, und ohne Ort liefert sie nichts.
- **Studierende suchen ein Fach, keinen Titel.** „DevOps“ und „Informatik“ haben kein Wort gemeinsam. Bei Werkstudentenjobs und Praktika wird deshalb jede Stelle in der Nähe geholt und dem nächsten von 25 Berufsfeldern zugeordnet. An 346 von Hand sortierten Titeln aus Hamburg und Stuttgart: ROC-AUC 0,98 für Informatik und 0,997 für Marketing, vorher 0,73 und 0,88.
- **Frag alle Treffer, aber zitiere.** In `ask_all.py` schreibt das Sprachmodell keine Antwort. Es nennt nur die Nummer der Zeile, die antwortet, und ob das Ja oder Nein heißt. Erfundene Zitate sind so nicht möglich. Teilt die Zeile kein wichtiges Wort und keine Bedeutung mit der Frage, zählt sie nicht.
- **2D ist eine echte Karte.** Die Kamera schaut durch ein langes Teleobjektiv senkrecht nach unten, damit sich kein Haus neigt. Der Vergleich mit der Karte auf openstreetmap.org zeigt dieselben Straßen, Häuser und Namen an denselben Stellen. Kirchen erkennt der Browser am eingetragenen Punkt und gibt ihnen Sandstein und Turmhelme. Das ist Schmuck, keine Vermessung.
- **Vom Angebot zum Auftrag.** Wer Gerüste vermietet, sucht keine Gerüstbauer, sondern Firmen, die gerade ein Dach oder eine Fassade gewonnen haben. `supplies.py` hält das für 25 Angebote fest: Vergabecodes, Wörter im Titel und Wörter, die nur so klingen. Eine Regel entscheidet, kein Sprachmodell, deshalb stimmt die Zahl auf der Seite „Aufträge“ mit dem Bericht überein. Für einen Kunden darf das Lesen 75 statt 8 Sekunden dauern, denn jede fehlende Anschrift ist ein Brief weniger.
- **Die Karte liegt auf dem eigenen Rechner.** `own_map.py` liest 2,3 Millionen benannte Orte aus einer Datei statt von öffentlichen Servern. Das ist für Kunden erlaubt und schneller: 0,1 bis 0,5 Sekunden pro Suche. Zum Vergleich mit dem Server: 168 statt 166 Zahnärzte im Umkreis von 15 km um Mainz, 161 davon gleich. Die übrigen liegen am Rand, weil beide die Stadtmitte etwas anders setzen.
- **Ein Name allein ist kein Beweis.** Kennen die Vergabedaten eine Firma nur mit Namen, sucht die App sie in der Datei. „Fischer GmbH“ darf dabei nicht zur Bäckerei Fischer nebenan werden. Ort oder Postleitzahl müssen stimmen, ein einzelnes Wort muss auch auf der Karte eine Firma sein, und zwei Standorte mit verschiedenen Anschriften gelten als unbekannt.
- **Wer persisch essen will, sucht kein beliebiges Restaurant.** „persiches Resturant“ brachte die 40 nächsten Restaurants und kein einziges persisches. `food.py` erkennt jetzt 80 Küchen und Gerichte, auch mit Tippfehlern, und fragt die Karte gleich danach. „Eine türkische Familie sucht ein Restaurant“ bleibt ein Restaurant. Was die Karte in einem Wort vermerkt, etwa Außenplätze oder veganes Essen, gilt als Beleg, auch wenn ein Ort keine Website hat (`facts.py`).
- **Jedes Wort zählt.** Die persische Küche war kein Einzelfall: Von 202 kurzen Eingaben zu allen 105 Suchzielen verlor die App bei 161 ein Wort, „Kinderarzt“ wurde zu Arztpraxis, „BMW“ und „Tennis“ verschwanden. `named.py` verbraucht jetzt jedes Wort der Reihe nach: eigene Sachen, Ort, Art des Ortes. Was übrig bleibt und kein Füllwort ist, muss ein Treffer zeigen. Rund 240 genaue Arten von Orten stehen in `kinds.txt`, jeder kann eine Zeile ergänzen.
- **Beleg vor Punktzahl.** Zuerst kommen Treffer, bei denen Karte oder Website zeigen, was verlangt war, mit der Stelle, an der es steht. Die anderen sind ausgeblendet und ein Klick holt sie zurück. Zeigt es niemand, sagt die App genau das. Eine Tanzschule ist kein Beleg für Salsa, ein Elektriker keiner für Solaranlagen: Solche Arten sind in `kinds.txt` mit `?` und `+` markiert.
- **Andere Worte, gleiche Sache.** Wer „Geigenunterricht“ sucht, ist mit „Violine“ bedient. `same.txt` sammelt solche Gruppen. Manche gelten nur in eine Richtung: Eine Dachterrasse ist eine Terrasse, eine Terrasse keine Dachterrasse. „Hunde sind nicht erlaubt“, „Montag geschlossen“ bei der Suche nach einem Schloss und ein Sprachmenü mit „Español“ zählen nicht.
- **Die Karte weiß mehr als Adressen.** `facts.txt` übersetzt 180 Angaben aus OpenStreetMap in Wünsche: Terrasse, Hund, Spielecke, Sterne, Sauna, Reifenservice, Kartenzahlung. Ein ausdrückliches Nein auf der Karte schließt einen Ort aus, wenn die Website nichts anderes sagt.
- **Öffnungszeiten sind eine Bedingung.** „Zahnarzt samstags“ und „Bar bis 2 Uhr“ werden gegen die Zeiten auf der Karte geprüft, sonst gegen die auf der Website. Bei Handwerkern nicht, denn die kommen ins Haus.
- **Ein zweiter Blick, bevor die App aufgibt.** „Farsi“ steht selten auf der Startseite einer Praxis. Zeigen es weniger als acht, liest die App Seiten über Team und Leistungen. Hat es laut Karte niemand in der Nähe, nennt sie die nächsten bis 50 km.
- **Tippfehler ändern keine Suche.** „kinderazt“ und „fahrad werkstat“ werden zu dem Wort, das gemeint war. Geändert wird nur, was niemand kennt, und nur in den Namen eines Ortes. Eine falsche Korrektur wäre schlimmer als keine.
- **Wer einen Ort nennt, sucht ihn.** „Irish Pub in Frankfurt“ hatte auf der Startseite kein Ziel, weil das kleine Modell ganze Sätze gelernt hat. Kurze Eingaben mit einer bekannten Art von Ort führen jetzt direkt zum Ziel. Wer etwas anbietet („Software für Dachdecker“), ist davon ausgenommen.
- **Nah vor fern.** „Shisha Bar Dortmund“ zeigte zuerst eine Lounge in 41 km Entfernung, weil ihr Name der Suche ähnlicher war als der Bar um die Ecke. Steht die Art des Ortes auf der Karte, zählt jetzt der Weg, danach, wie deutlich die Website den Wunsch nennt, und kaum noch der Klang des Namens. Ein Lokal ohne Website ist ein vollwertiger Treffer.
- **Ein „gern“ ist kein Muss.** „Koch in Leipzig, am liebsten vegane Küche“ schließt niemanden aus. Wer den Wunsch zeigt, bekommt einen Bonus und steht vorn, mit der Stelle, die ihn belegt. Dasselbe gilt für das, was jemand mitbringt: Zu „unsere Jazzband“ passen zuerst Bühnen, auf denen Jazz läuft.
- **Was ein Ort nicht sein darf.** Ein Fitnessstudio bietet Gymnastik an und ist kein Turnverein, eine Bürgergeldberatung keine Unternehmensberatung, „Autohaus Wollertz“ kein Wollladen. Solche Grenzen stehen in der fünften Spalte von `kinds.txt`, ein `!` verlangt einen Verein.
- **Eine Prüfung prüft nur, was man ihr sagt.** Die Muster in `eval/searches.tsv` nannten 95 % der Treffer richtig. Beim Lesen aller 1.961 Treffer von Hand fielen rund hundert auf, die trotzdem falsch waren, weil „berat“ oder „sport“ als Muster genügte. Seitdem sind 49 Muster neu geschrieben, die meisten strenger, der Ort zählt mit, und jeder gefundene Fehler steht in `tests/test_fitting.py`.
- **Ortsnamen, wie man sie schreibt.** „Frankfurt“ ist die große Stadt, „Halle“ ist Halle (Saale), „Frankfurt-Höchst“ der Stadtteil und „60311“ eine Postleitzahl. Ein Bundesland ist zu groß für einen Umkreis, das sagt die App.
- **Erst die Anschrift, dann der Rang.** Ein Kunde bezahlt Briefe. Deshalb werden für Aufträge anderthalbmal so viele Firmen gelesen, und wer keine Anschrift hat, macht dem Nächstbesten Platz. Vorher hatten 82 % der gelieferten Firmen eine Anschrift, jetzt 97 %.
- **Wer wartet, kommt zuerst dran.** Eine Grafikkarte beantwortet eine Frage nach der anderen. Verbesserte die KI im Hintergrund noch Briefe, dauerte das Lesen einer neuen Beschreibung 38 Sekunden. `llm/turns.py` bricht Hintergrundarbeit sofort ab und beginnt sie später neu, jetzt sind es etwa 5 Sekunden.
- **Akku vor Feinschliff.** Ohne Netzteil verbessert die lokale KI keine Texte im Hintergrund. Dauerbetrieb leerte einen vollen Laptop-Akku in unter einer halben Stunde.
- **Im Zweifel weiter weg.** Die offene Karte kennt wenige Handwerker. Finden sich ab 10 km Umkreis weniger als 15 Orte, sucht die App bis mindestens 25 km. Wer einen kleineren Umkreis wählt, bekommt nichts Entferntes.
- **Suchen statt posten.** Früher führten 147 Ziele rund um Menschen zu einem Plan mit Beiträgen. Wer einen Partner sucht, will aber jemanden finden und nichts veröffentlichen. Jetzt führt jedes Ziel zu Orten und Gruppen in der Nähe und zu den Seiten, auf denen diese Leute sind. Beitragspläne von früher lassen sich weiter öffnen, neue bietet die App nicht an.
- **Zu jeder Suche die passende Quelle.** `where.txt` nennt für jedes Ziel die Seiten, mit einem Satz, warum. LinkedIn steht bei Firmenkunden vorn und bei Partnersuche, Freunden und WG nie, das prüft ein Test. Die App liest diese Seiten nicht, viele verbieten das. Sie öffnet auf einen Klick die fertige Suche im Browser des Nutzers. Wo eine Adresse keine Suchwörter annimmt, öffnet sich die Startseite, und die Wörter lassen sich kopieren.
