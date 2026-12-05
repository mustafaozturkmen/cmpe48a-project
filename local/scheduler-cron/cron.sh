#!/bin/sh
# Stand-in for Cloud Scheduler: call the scheduler function every 60 s.
URL="${SCHEDULER_URL:-http://fn-broadcast-scheduler:8091}"
while true; do
  echo "[cron] $(date -u +%FT%TZ) POST $URL -> $(curl -s -o /dev/null -w '%{http_code}' -m 30 -X POST "$URL" || echo fail)"
  sleep "${INTERVAL_S:-60}"
done
