# Arbeiten für Kunden

```bash
./start.sh --business
```

öffnet ReachPilot im Kundenmodus auf http://127.0.0.1:8010, mit einer eigenen Datenbank in `data/business`. Deine privaten Suchen bleiben davon getrennt.

## Welche Quellen im Kundenmodus an sind

| Quelle | Kundenmodus | Grund |
|---|---|---|
| Vergabedaten des Bundes | an | CC0 |
| CORDIS, EU-Forschungsprojekte | an | CC BY 4.0, mit Quellenangabe |
| OpenStreetMap über öffentliche Server | aus | Overpass verbietet gewerbliche Apps, Nominatim das Abfragen aller Orte einer Gegend |
| OpenStreetMap aus eigener Datei | an, sobald `data/places.db` da ist | ODbL, mit Quellenangabe |
| Jobbörse der Bundesagentur für Arbeit | aus | seit 10. November 2026 nur mit Erlaubnis |
| Arbeitnow | aus | gewerblich nur nach Absprache |

Die 3D-Stadt zeigt weiter Karten von OpenFreeMap, das ist gewerblich erlaubt.

## Eigene Ortsdatenbank

```bash
.venv/bin/pip install osmium
.venv/bin/python scripts/build_places.py germany-latest.osm.pbf
```

Den Auszug gibt es bei [Geofabrik](https://download.geofabrik.de/europe/germany.html), Deutschland hat etwa 4,9 GB. Auf einem Laptop dauert das Umwandeln gut vier Minuten und braucht 9 GB Arbeitsspeicher. Heraus kommen 2,3 Millionen Orte in 900 MB, der Auszug kann danach gelöscht werden. Für neuere Daten das Ganze wiederholen, einmal im Quartal genügt.

Danach stehen Treffer aus der Karte in weniger als einer halben Sekunde da, auch bei privaten Suchen. Der öffentliche Server wird im Kundenmodus gar nicht mehr gefragt, privat nur noch für die Anschrift einzelner Treffer ohne Hausnummer.

Bei Aufträgen hilft die Datei ein zweites Mal: Fehlt in der Bekanntmachung die Straße oder die Website, sucht die App die Firma dort. Name und Ort müssen passen. Der Bericht schreibt dann „Anschrift: OpenStreetMap“ dazu.

**Offene Frage zur Lizenz.** Weniger als 100 Einträge gelten nach der [Leitlinie der OpenStreetMap-Stiftung](https://osmfoundation.org/wiki/Licence/Community_Guidelines/Substantial_-_Guideline) als unwesentlich, wiederholte kleine Auszüge zählen aber zusammen. In den Proben kamen 8 von 175 Anschriften aus der Karte. Wer viele Kunden beliefert, sollte das prüfen lassen oder diese Firmen weglassen.

## Ablauf für einen Kunden

1. Unter „Firma“ die Website des Kunden eintragen und die Angaben mit ihm prüfen.
2. Unter „Aufträge“ Region und Umkreis eingeben. Die App zählt für 25 Angebote, wie viele Firmen im letzten Monat einen passenden Auftrag gewonnen haben. Angebot wählen, einen Satz für den Brief schreiben, suchen. Das dauert etwa eine halbe Minute.
3. Treffer durchsehen und unpassende aussortieren. Das dauert länger als die Suche und ist der eigentliche Wert.
4. Bericht und Briefe öffnen und als PDF drucken. Danach „Als geliefert merken“ drücken.
5. Antworten im Verlauf eintragen. Der nächste Bericht zählt sie mit.
6. Im nächsten Monat „Neue suchen“ drücken. Bericht und Briefe enthalten dann nur Firmen, die neu sind oder wieder einen Auftrag gewonnen haben.

Die App liest mehr Firmen, als bestellt sind, und nimmt die besten mit Anschrift. In sechs Proben zu je 30 Firmen hatten 175 von 180 eine. Gibt es in einer Region zu wenige, stehen am Ende auch Firmen ohne Brief im Bericht.

Bevor du Geld nimmst: Gewerbe, Impressum, Datenschutzerklärung, Vertrag zur Auftragsverarbeitung und AGB. Das ist keine Rechtsberatung.
