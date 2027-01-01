#!/bin/bash
# 隔离实例：库的副本、工作区里的 web/、关掉日程、一把连不上任何地方的模型钥匙。给开发和验收用，不碰 8000端口和正式库。
#
#   bash tools/dev-instance.sh start   没有副本就先复制一份库，再起 8031 端口
#   bash tools/dev-instance.sh status
#   bash tools/dev-instance.sh stop    只停自己起的那个进程；端口被别的程序占着就不管
#   bash tools/dev-instance.sh fresh   停下、换成新复制的库、再起
#
# 端口默认 8031（HUB_DEV_PORT），目录默认 /tmp/hub-live/data（HUB_DEV_DIR）。目录在 /tmp 里，重启后可能没有，start 会重建。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="${HUB_DEV_DIR:-/tmp/hub-live/data}"
PORT="${HUB_DEV_PORT:-8031}"
PYTHON="$ROOT/backend/.venv/bin/python"

pid_on_port() { lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | head -n 1 || true; }

stop_instance() {
  local pid
  pid="$(pid_on_port)"
  if [ -z "$pid" ]; then echo "nothing listens on $PORT"; return 0; fi
  if ! ps -o command= -p "$pid" | grep -q "dev-instance.py"; then
    echo "port $PORT is held by another program (pid $pid); left alone"; return 1
  fi
  kill "$pid"
  for _ in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
  echo "stopped (pid $pid)"
}

show_status() {
  curl -sS -m 5 "http://127.0.0.1:$PORT/api/system/status" | "$PYTHON" -c '
import json, sys
d = json.load(sys.stdin)
print("demo_mode", d.get("demo_mode"), "| llm", (d.get("llm") or {}).get("mode"), "| active_runs", d.get("active_runs"), "| counts", d.get("counts"))' \
    || { echo "no answer on $PORT"; tail -n 5 "$DIR/server.out" 2>/dev/null; exit 1; }
}

start_instance() {
  if [ -n "$(pid_on_port)" ]; then
    echo "already listening on $PORT (pid $(pid_on_port))"
  else
    mkdir -p "$DIR"
    if [ ! -f "$DIR/hub.db" ]; then "$PYTHON" "$ROOT/tools/dev-instance.py" copy --data-dir "$DIR"; fi
    nohup "$PYTHON" "$ROOT/tools/dev-instance.py" spawn --data-dir "$DIR" --port "$PORT" > /dev/null 2>&1
    for _ in $(seq 1 80); do
      sleep 0.5
      curl -fsS -m 2 "http://127.0.0.1:$PORT/api/system/status" > /dev/null 2>&1 && break
    done
    echo "started on $PORT (pid $(pid_on_port))"
  fi
  show_status
}

case "${1:-}" in
  start) start_instance ;;
  stop) stop_instance ;;
  status) show_status ;;
  fresh) stop_instance; mkdir -p "$DIR"; "$PYTHON" "$ROOT/tools/dev-instance.py" copy --data-dir "$DIR"; start_instance ;;
  *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
