#!/usr/bin/env bash
# Native dev: API (uvicorn --reload) + worker + Vite web, one terminal, Ctrl-C stops all.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
API_PORT="${API_PORT:-8000}"
export STUDIO_API_URL="http://127.0.0.1:${API_PORT}"

pids=()
run() {  # run <name> <color> <cmd...>: prefix every output line with the service name
  local name=$1 color=$2; shift 2
  ( "$@" 2>&1 | sed -u "s/^/$(printf '\033[%sm%-6s\033[0m| ' "$color" "$name")/" ) &
  pids+=($!)
}
cleanup() {
  trap - INT TERM EXIT
  echo; echo "stopping…"
  # TERM the worker first so it requeues its running job cleanly
  pkill -TERM -f "studio worker" 2>/dev/null
  for p in "${pids[@]}"; do kill -TERM -- "-$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null; done
  wait 2>/dev/null
}
trap cleanup INT TERM EXIT
set -m  # each background job gets its own process group so we can signal the whole pipeline

run api 36 uv --directory backend run uvicorn studio.api.main:app --reload \
  --reload-dir studio --host 127.0.0.1 --port "$API_PORT"
run worker 33 uv --directory backend run studio worker
run web 35 pnpm --dir web dev
echo "web: http://127.0.0.1:5173   api: http://127.0.0.1:${API_PORT}/docs"
wait
