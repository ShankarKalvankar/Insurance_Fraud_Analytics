#!/usr/bin/env bash
# Start / stop / check the API (:8000) and the UI (:5173).
# Usage: ./start.sh [start|stop|status]     (default: start)
# Only stops processes this script started (pids kept in var/*.pid).
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT" || exit 1
mkdir -p var
export PATH="$HOME/.local/node/bin:$PATH"

alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }

start_api() {
  if alive var/api.pid; then echo "API already running (pid $(cat var/api.pid))"; return; fi
  (cd "$ROOT/backend" && exec setsid nohup "$ROOT/.venv/bin/uvicorn" app.main:app --host 0.0.0.0 --port 8000 \
    > "$ROOT/var/api.log" 2>&1 < /dev/null) &
  echo $! > var/api.pid
  echo "API starting (pid $(cat var/api.pid)), log: var/api.log"
}

start_ui() {
  if alive var/ui.pid; then echo "UI already running (pid $(cat var/ui.pid))"; return; fi
  (cd "$ROOT/frontend" && exec setsid nohup npm run dev -- --host 0.0.0.0 --port 5173 \
    > "$ROOT/var/ui.log" 2>&1 < /dev/null) &
  echo $! > var/ui.pid
  echo "UI starting (pid $(cat var/ui.pid)), log: var/ui.log"
}

stop_one() {
  if alive "var/$1.pid"; then
    pid="$(cat "var/$1.pid")"
    # npm spawns children: stop the whole process group we created with setsid
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null
    echo "stopped $1 (pid $pid)"
  else
    echo "$1 not running (from this script)"
  fi
  rm -f "var/$1.pid"
}

status() {
  echo "API: $(curl -s -m 3 localhost:8000/api/health || echo 'not responding')"
  echo "UI : HTTP $(curl -s -m 3 -o /dev/null -w '%{http_code}' localhost:5173)"
}

case "${1:-start}" in
  start)
    start_api; start_ui
    for _ in $(seq 1 30); do
      curl -sf -m 2 localhost:8000/api/health > /dev/null && curl -sf -m 2 -o /dev/null localhost:5173 && break
      sleep 1
    done
    status
    echo "Open http://localhost:5173 (forward ports 5173 and 8000 in VS Code). User: analyst, password: ANALYST_PASSWORD in .env"
    ;;
  stop) stop_one ui; stop_one api ;;
  status) status ;;
  *) echo "Usage: $0 [start|stop|status]"; exit 1 ;;
esac
