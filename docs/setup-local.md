# ReachPilot auf dem eigenen Laptop starten (Ubuntu)

Diese Anleitung bringt ReachPilot Schritt für Schritt zum Laufen, zuerst im Demo-Modus, dann mit einem echten KI-Modell.

## 1. Voraussetzungen prüfen

```bash
python3 --version      # 3.12 oder neuer
git --version
```

Fehlt Python 3.12: `sudo apt install python3.12 python3.12-venv`.

## 2. Projekt holen und einrichten

```bash
cd ~/Projekte                       # oder ein anderer Ordner
git clone https://github.com/p2keshtidar/ReachPilot.git
cd ReachPilot
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 3. Tests laufen lassen

```bash
pytest -q
```

Erwartet: mehr als 3.000 bestandene Tests. Die Tests brauchen kein Internet.

## 4. Demo starten

```bash
REACHPILOT_DEMO=1 uvicorn reachpilot.main:app --reload
```

Öffne http://localhost:8000 und schreib in das Suchfeld, was du willst, zum Beispiel
„Wir verkaufen ein Online-Reservierungssystem an Restaurants in Frankfurt“. Wähle das vorgeschlagene Ziel, prüfe die Angaben im
Formular und klicke auf „Suche starten“. Nach ein paar Sekunden siehst du die Rangliste mit Karte, Briefen und Anrufliste.
Beenden mit `Strg+C`.

## 5. Echtes KI-Modell einrichten

### Variante A: kostenlos und lokal mit Ollama

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull gemma4:e4b
ollama pull embeddinggemma   # klein (600 MB), macht die Suche schnell
ollama pull nomic-embed-text
```

### Variante B: Claude oder OpenAI (kostet wenige Cent pro Suche)

API-Schlüssel in der Konsole des Anbieters erstellen.

### Einstellungen

```bash
cp .env.example .env
nano .env
```

Wichtige Zeilen:

```
REACHPILOT_DEMO=0
REACHPILOT_LLM=ollama                 # oder anthropic / openai
REACHPILOT_EMBED=ollama               # oder hash / openai
REACHPILOT_SENDER_NAME=Dein Name
REACHPILOT_CONTACT_EMAIL=deine@adresse.de
# REACHPILOT_ANTHROPIC_API_KEY=...   (nur bei anthropic)
```

## 6. Absender und Unterlagen

Starte die App (`./start.sh`, mit `./start.sh --icon` steht sie auch im Startmenü) und öffne „Einstellungen“. Trag unter „Über dich“ Name und Anschrift ein, sie stehen
dann in Briefen und unter Nachrichten. Dort siehst du auch, ob das Sprachmodell erreichbar ist, und kannst eine Sicherung herunterladen.

Öffne danach „Unterlagen“ und lade deinen Lebenslauf (PDF) oder
deine Produktbeschreibung hoch. Für Bewerbungen „bei Bewerbungen anhängen“ ankreuzen.

## Konten

Beim ersten Öffnen legst du ein Konto an. Es übernimmt alle bisherigen Suchen und Unterlagen. Schreib den Wiederherstellungs-Code auf. Weitere
Personen registrieren sich auf derselben Seite und sehen nur ihre eigenen Daten. Diese Daten liegen in `data/user/accounts`, ein Ordner je Konto.
Sichere diesen Ordner mit, wenn du deine Festplatte sicherst.

```bash
python -m reachpilot.users list                      # wer ein Konto hat
python -m reachpilot.users reset anna@example.org    # neuer Wiederherstellungs-Code
```

| Einstellung in `.env` | Bedeutung |
|---|---|
| `REACHPILOT_REGISTER_OPEN=0` | Niemand kann sich mehr selbst registrieren. |
| `REACHPILOT_SEARCHES_AT_ONCE=6` | So viele Suchen laufen nebeneinander. |
| `REACHPILOT_ACCOUNTS=0` | Ohne Konten wie früher, nur für einen Computer, den niemand sonst benutzt. |
| `REACHPILOT_LINKEDIN_CLIENT_ID`, `REACHPILOT_LINKEDIN_CLIENT_SECRET` | Aus einer eigenen App auf linkedin.com/developers mit dem Produkt „Sign In with LinkedIn using OpenID Connect“ und der Rückadresse `http://127.0.0.1:8000/connect/linkedin/back`. Dann erscheint in den Einstellungen „Mit LinkedIn verbinden“. |

## 7. E-Mail-Versand (nur für Bewerbungen oder Kontakte mit Einwilligung)

Für Gmail: Google-Konto → Sicherheit → 2-Faktor aktivieren → „App-Passwörter“ → neues Passwort erzeugen. In `.env`:

```
REACHPILOT_SMTP_HOST=smtp.gmail.com
REACHPILOT_SMTP_PORT=587
REACHPILOT_SMTP_USER=deine@gmail.com
REACHPILOT_SMTP_PASSWORD=das-app-passwort
REACHPILOT_SMTP_SENDER=Dein Name <deine@gmail.com>
```

Die `.env`-Datei steht in `.gitignore` und landet nie auf GitHub.

## 8. Genauigkeit messen

Öffne eine fertige Suche, klicke auf „Treffer bewerten“ und bewerte mindestens 20 Treffer. Danach (Zahl = Nummer der Suche in der Adresse):

```bash
python scripts/evaluate_real.py 2
```

Das Ergebnis steht in `docs/eval-real.md`, nur Zahlen, keine Firmennamen.

## 9. Wenn etwas nicht klappt

| Meldung | Lösung |
|---|---|
| `arbeitsagentur: Fehler (HTTPStatusError…)` | Die Jobbörsen-API hat sich geändert (zuletzt von `v4` auf `v6`). Die Adresse steht in `reachpilot/sources/ba_jobs.py`. |
| `openstreetmap: Fehler (ReadTimeout)` | Overpass ist überlastet. Später erneut auf „Weitere suchen“ klicken. |
| Die Suche dauert mehrere Minuten | Läuft der Laptop auf Akku, sind Prozessor und Grafikkarte stark gedrosselt. Netzteil anschließen. |
| Neue Läden fehlen in der Karte | Antworten der Karte bleiben sieben Tage in `data/user/map`. Ordner löschen, dann wird neu gefragt. |
| `Invalid model output` | Kleines lokales Modell: anderes Modell probieren (`ollama pull qwen2.5:7b`, `REACHPILOT_OLLAMA_MODEL=qwen2.5:7b`). |
| „Das Sprachmodell antwortet nicht“ auf der Startseite | Ollama starten: `ollama serve`. Suchen geht auch ohne, nur Prüfung und Texte fehlen dann. |
