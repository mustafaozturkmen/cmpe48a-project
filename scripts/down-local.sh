#!/usr/bin/env bash
# Stop the local stack. Usage: scripts/down-local.sh [-v]   (-v also removes volumes, i.e. the DB)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARGS=()
[ "${1:-}" = "-v" ] && ARGS=(-v)
docker compose -f "$ROOT/local/docker-compose.yml" down "${ARGS[@]}"
