#!/usr/bin/env bash
# End-to-end suite against the RUNNING local stack (start it first with scripts/up-local.sh).
# Talks to the gateway (:8080) like a client and uses host ffmpeg as the player. Does not reset the DB.
# Usage: scripts/test-e2e.sh [pytest args...]   (E2E_BASE_URL / E2E_SCHEDULER_URL override the defaults)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Same lock as the other suites: runs are serialised.
exec 9>/tmp/ninetyplus-test.lock
if command -v flock >/dev/null 2>&1; then
  flock 9
fi

VENV="$ROOT/tests/.venv"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV" || exit 2
fi
"$VENV/bin/python" -m pip install -q -r tests/requirements.txt || exit 2

curl -fsS -o /dev/null "${E2E_BASE_URL:-http://localhost:8080}/api/healthz" \
  || { echo "!! local stack is not up: run scripts/up-local.sh first" >&2; exit 3; }

"$VENV/bin/python" -m pytest tests/e2e "$@"
