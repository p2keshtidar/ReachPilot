#!/usr/bin/env bash
# ./start.sh              starts ReachPilot and opens it in the browser
# ./start.sh --business   for work done for customers, see docs/business.md
# ./start.sh --icon       puts it into the menu of the desktop (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
port="${REACHPILOT_PORT:-8000}"
if [ "${1:-}" = "--business" ]; then  # work for customers: allowed sources only, and nothing mixed with private searches
  port="${REACHPILOT_PORT:-8010}"
  mkdir -p data/business
  export REACHPILOT_BUSINESS=1 REACHPILOT_DB_URL="sqlite:///./data/business/reachpilot.db" REACHPILOT_DATA_DIR="./data/business"
fi
url="http://127.0.0.1:$port"

if [ "${1:-}" = "--icon" ]; then
  apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$apps"
  icon="$(find "$PWD/reachpilot/static" -maxdepth 1 -name 'icon*.svg' -o -maxdepth 1 -name 'favicon.svg' | head -1)"
  printf '[Desktop Entry]\nType=Application\nName=ReachPilot\nComment=Finden, prüfen, anschreiben\nExec="%s/start.sh"\nIcon=%s\nTerminal=true\nCategories=Office;\n' "$PWD" "$icon" > "$apps/reachpilot.desktop"
  echo "ReachPilot steht jetzt im Menü."
  exit 0
fi

show() { xdg-open "$url" >/dev/null 2>&1 || open "$url" >/dev/null 2>&1 || echo "Öffne $url im Browser."; }

if curl -fs -o /dev/null "$url/health"; then
  echo "ReachPilot läuft schon: $url"
  show
  exit 0
fi
if [ ! -x .venv/bin/uvicorn ]; then
  echo "Ich richte ReachPilot einmal ein, das dauert ein paar Minuten."
  python3 -m venv .venv
  .venv/bin/pip install -q -e .
fi
(for _ in $(seq 60); do sleep 0.5; curl -fs -o /dev/null "$url/health" && { show; break; }; done) &
echo "ReachPilot startet auf $url. Beenden mit Strg+C."
exec .venv/bin/uvicorn reachpilot.main:app --host 127.0.0.1 --port "$port"
