#!/usr/bin/env bash
# Start the API (:8000) and the UI dev server (:5173) together. Ctrl+C stops both (only these two processes).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/node/bin:$PATH"
[ -x "$ROOT/.venv/bin/uvicorn" ] || { echo "No .venv yet: run 'make setup' first"; exit 1; }
[ -f "$ROOT/var/fraud.duckdb" ] || { echo "No database yet: run 'make data' first"; exit 1; }
command -v npm >/dev/null || { echo "npm not found (Node 24 LTS expected at ~/.local/node/bin)"; exit 1; }

(cd "$ROOT/backend" && exec ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000) & API=$!
(cd "$ROOT/frontend" && exec npm run dev) & UI=$!
stop() { kill "$API" "$UI" 2>/dev/null; wait "$API" "$UI" 2>/dev/null; exit 0; }
trap stop INT TERM
echo "API  http://localhost:8000/docs   UI  http://localhost:5173   (Ctrl+C stops both)"
wait -n "$API" "$UI"; echo "one of the servers stopped; stopping the other"; stop
