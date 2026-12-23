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

Erwartet: `259 passed`. Die Tests brauchen kein Internet.

## 4. Demo starten

```bash
REACHPILOT_DEMO=1 uvicorn reachpilot.main:app --reload
```

Öffne http://localhost:8000, wähle „Ich will Firmen erreichen“ und „Kunden gewinnen“ und beschreibe z. B.
„Ich verkaufe ein Online-Reservierungssystem für Restaurants in Frankfurt“. Prüfe die Angaben im Formular und klicke auf „Suche starten“. Nach ein paar Sekunden siehst du die Rangliste.
Beenden mit `Strg+C`.

## 5. Echtes KI-Modell einrichten

### Variante A: kostenlos und lokal mit Ollama

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1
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

## 6. Unterlagen hochladen

Starte die App (`uvicorn reachpilot.main:app`), öffne „Meine Unterlagen“ und lade deinen Lebenslauf (PDF) oder
deine Produktbeschreibung hoch. Für Bewerbungen „bei Bewerbungen anhängen“ ankreuzen.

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
| `Invalid model output` | Kleines lokales Modell: anderes Modell probieren (`ollama pull qwen2.5:7b`, `REACHPILOT_OLLAMA_MODEL=qwen2.5:7b`). |
| Seite lädt ohne Schrift | Ohne Internet fehlt die Webschrift; die App funktioniert trotzdem. |
