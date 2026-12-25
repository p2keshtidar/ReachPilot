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

Den Auszug gibt es bei [Geofabrik](https://download.geofabrik.de/europe/germany.html), Deutschland hat etwa 4,9 GB. Danach fragt die App keinen Kartenserver mehr, auch bei privaten Suchen.

## Ablauf für einen Kunden

1. Unter „Firma“ die Website des Kunden eintragen und die Angaben mit ihm prüfen.
2. Eine Suche mit Anlass starten. Bei Bauaufträgen mehrere Suchwörter nennen, zum Beispiel Rohbau, Dach und Fassade.
3. Treffer durchsehen und unpassende aussortieren. Das dauert länger als die Suche und ist der eigentliche Wert.
4. „Weitere Möglichkeiten“, „Bericht für Kunden“ öffnen und als PDF drucken, dazu alle Briefe.
5. Antworten im Verlauf eintragen. Der nächste Bericht zählt sie mit.

Bevor du Geld nimmst: Gewerbe, Impressum, Datenschutzerklärung, Vertrag zur Auftragsverarbeitung und AGB. Das ist keine Rechtsberatung.
