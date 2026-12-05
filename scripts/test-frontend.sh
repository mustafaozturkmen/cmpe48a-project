#!/usr/bin/env bash
# Browser tests of the frontend against the RUNNING local stack (start it first with scripts/up-local.sh).
# Headless Chrome via Playwright (uses the system google-chrome; FRONTEND_BROWSER=chromium to use Playwright's own,
# after `tests/frontend/.venv/bin/playwright install chromium`). Creates fresh users + start-now broadcasts; no DB reset.
# Usage: scripts/test-frontend.sh [pytest args...]   (E2E_BASE_URL overrides http://localhost:8080;
#        FRONTEND_SHOTS=<dir> saves a screenshot of each failing test)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Same lock as the other suites: runs are serialised.
exec 9>/tmp/ninetyplus-test.lock
if command -v flock >/dev/null 2>&1; then
  flock 9
fi

VENV="$ROOT/tests/frontend/.venv"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV" || exit 2
fi
"$VENV/bin/python" -m pip install -q -r tests/frontend/requirements.txt || exit 2

curl -fsS -o /dev/null "${E2E_BASE_URL:-http://localhost:8080}/api/healthz" \
  || { echo "!! local stack is not up: run scripts/up-local.sh first" >&2; exit 3; }

cd tests/frontend && exec "$VENV/bin/python" -m pytest . "$@"
