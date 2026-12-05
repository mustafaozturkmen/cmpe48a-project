#!/usr/bin/env bash
# Run the backend black-box suite against a throw-away docker stack.
# Usage: scripts/test-backend.sh [pytest args...]    (KEEP_STACK=1 keeps the stack up)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Serialise concurrent runs (fixed project name and ports): later runs wait for the earlier one.
exec 9>/tmp/ninetyplus-test.lock
if command -v flock >/dev/null 2>&1; then
  flock 9
fi

COMPOSE=(docker compose -f tests/docker-compose.test.yml -p ninetyplus-test)
VENV="$ROOT/tests/.venv"

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV" || exit 2
fi
"$VENV/bin/python" -m pip install -q -r tests/requirements.txt || exit 2

teardown() {
  if [ "${KEEP_STACK:-0}" = "1" ]; then
    echo ">> KEEP_STACK=1: leaving stack up (docker compose -f tests/docker-compose.test.yml -p ninetyplus-test down -v)"
  else
    "${COMPOSE[@]}" down -v >/dev/null 2>&1
  fi
}
trap teardown EXIT

echo ">> building and starting test stack"
"${COMPOSE[@]}" up --build -d || { "${COMPOSE[@]}" logs --tail=50; exit 3; }

export API_URL="${API_URL:-http://localhost:18000}"
export STATS_URL="${STATS_URL:-http://localhost:18001}"
export INTERNAL_SECRET="${INTERNAL_SECRET:-test-internal-secret}"
export WATCH_TOKEN_SECRET="${WATCH_TOKEN_SECRET:-test-watch-secret}"
export JWT_SECRET="${JWT_SECRET:-test-jwt-secret}"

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
wait_for "$STATS_URL/stats/healthz" || exit 3

"$VENV/bin/python" -m pytest tests/backend "$@"
RC=$?
exit "$RC"
