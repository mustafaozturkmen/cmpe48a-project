#!/usr/bin/env bash
# Run the origin black-box suite (agent + nginx + ffmpeg) against a throw-away docker stack.
# Usage: scripts/test-origin.sh [pytest args...]    (KEEP_STACK=1 keeps the stack up)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Same lock as scripts/test-backend.sh: runs are serialised.
exec 9>/tmp/ninetyplus-test.lock
if command -v flock >/dev/null 2>&1; then
  flock 9
fi

export ORIGIN_COMPOSE="tests/docker-compose.origin.yml"
export ORIGIN_PROJECT="ninetyplus-origin-test"
COMPOSE=(docker compose -f "$ORIGIN_COMPOSE" -p "$ORIGIN_PROJECT")
VENV="$ROOT/tests/.venv"

command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || { echo "!! ffmpeg/ffprobe required on the host" >&2; exit 2; }
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV" || exit 2
fi
"$VENV/bin/python" -m pip install -q -r tests/requirements.txt || exit 2

teardown() {
  if [ "${KEEP_STACK:-0}" = "1" ]; then
    echo ">> KEEP_STACK=1: leaving stack up (${COMPOSE[*]} down -v)"
  else
    "${COMPOSE[@]}" down -v >/dev/null 2>&1
  fi
}
trap teardown EXIT

echo ">> building and starting origin test stack"
"${COMPOSE[@]}" up --build -d || { "${COMPOSE[@]}" logs --tail=50; exit 3; }

export API_URL="${ORIGIN_API_URL:-http://localhost:18100}"
export ORIGIN_URL="${ORIGIN_URL:-http://localhost:18082}"
export EDGE_URL="${EDGE_URL:-http://localhost:18081}"
export GCS_URL="${GCS_URL:-http://localhost:14443}"
export INTERNAL_SECRET="${INTERNAL_SECRET:-test-internal-secret}"
export WATCH_TOKEN_SECRET="${WATCH_TOKEN_SECRET:-test-watch-secret}"

wait_for() {
  local url="$1" deadline=$((SECONDS + 120))
  until curl -fsS -o /dev/null "$url" 2>/dev/null; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "!! timeout waiting for $url" >&2
      "${COMPOSE[@]}" logs --tail=80 >&2
      return 1
    fi
    sleep 1
  done
  echo ">> up: $url"
}
wait_for "$API_URL/healthz" || exit 3
wait_for "$ORIGIN_URL/healthz" || exit 3
wait_for "$EDGE_URL/healthz" || exit 3

"$VENV/bin/python" -m pytest tests/origin "$@"
RC=$?
[ "$RC" -ne 0 ] && "${COMPOSE[@]}" logs --tail=60 origin
exit "$RC"
