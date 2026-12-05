#!/usr/bin/env bash
# Create 2 live broadcasts right now (local stack). Usage: scripts/start-now.sh [base_url]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-http://localhost:8080}"
SECRET="$(grep '^INTERNAL_SECRET=' "$ROOT/local/.env" | cut -d= -f2-)"
curl -fsS -X POST -H "X-Internal-Secret: $SECRET" "$BASE/api/internal/broadcasts/start-now"
echo
