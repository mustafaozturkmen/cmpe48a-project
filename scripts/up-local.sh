#!/usr/bin/env bash
# Bring the whole stack up locally. Usage: scripts/up-local.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
COMPOSE=(docker compose -f local/docker-compose.yml)

if [ ! -f local/.env ]; then
  echo "generating local/.env"
  r() { openssl rand -hex 16; }
  printf 'POSTGRES_PASSWORD=%s\nJWT_SECRET=%s\nWATCH_TOKEN_SECRET=%s\nINTERNAL_SECRET=%s\n' "$(r)" "$(r)" "$(r)" "$(r)" > local/.env
fi

[ "$(ls media/videos/*.mp4 2>/dev/null | wc -l)" -ge 4 ] || data/prepare_test_media.sh
for v in media/videos/*.mp4; do
  slug="$(basename "$v" .mp4)"
  if [ ! -f "media/stats/processed/$slug/meta.json" ]; then
    dur="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$v" | cut -d. -f1)"
    data/generate_fake_events.py --slug "$slug" --duration "$dur" --seed "${slug//[!0-9]/}"
  fi
done

"${COMPOSE[@]}" up --build -d

wait_for() { # name url
  printf 'waiting for %s ' "$1"
  for _ in $(seq 1 90); do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$2" || true)
    if [ "$code" = "200" ]; then echo ok; return 0; fi; sleep 2; printf .
  done
  echo " TIMEOUT"; "${COMPOSE[@]}" ps; exit 1
}
wait_for gateway/api http://localhost:8080/api/healthz
wait_for live-stats  http://localhost:8080/stats/healthz
wait_for frontend    http://localhost:8080/
wait_for video-edge  http://localhost:8081/healthz
wait_for origin      http://localhost:8082/healthz
printf 'waiting for fake-gcs '; until curl -fs -o /dev/null http://localhost:4443/storage/v1/b; do sleep 1; printf .; done; echo ok
printf 'waiting for fn-on-match-upload '; until [ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8090/ || true)" != "000" ]; do sleep 1; printf .; done; echo ok

scripts/upload-matches-local.sh
scripts/start-now.sh || echo "WARNING: start-now failed (no ready matches? check fn-on-match-upload logs)"
echo
echo "90+ is up: http://localhost:8080"
