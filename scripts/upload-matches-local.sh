#!/usr/bin/env bash
# Upload media/ matches to fake-gcs (video, events, meta LAST), then fire the storage
# CloudEvent at fn-on-match-upload for each meta.json (fake-gcs has no Eventarc).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GCS="${GCS_URL:-http://localhost:4443}"
FN="${FN_ON_MATCH_UPLOAD_URL:-http://localhost:8090}"
BUCKET="${BUCKET:-ninetyplus-media}"
VID="$ROOT/media/videos"; STATS="$ROOT/media/stats/processed"

curl -s -o /dev/null -X POST "$GCS/storage/v1/b?project=local" -H 'Content-Type: application/json' \
  -d "{\"name\":\"$BUCKET\"}" || true   # already exists is fine

upload() { # file objectname contenttype
  curl -fsS -o /dev/null -X POST -H "Content-Type: $3" --data-binary "@$1" \
    "$GCS/upload/storage/v1/b/$BUCKET/o?uploadType=media&name=${2//\//%2F}"
}

for meta in "$STATS"/*/meta.json; do
  slug="$(basename "$(dirname "$meta")")"
  [ -f "$VID/$slug.mp4" ] || { echo "skip $slug: no video"; continue; }
  echo "uploading $slug"
  upload "$VID/$slug.mp4" "matches/$slug/video.mp4" video/mp4
  upload "$STATS/$slug/events.json" "matches/$slug/events.json" application/json
  upload "$meta" "matches/$slug/meta.json" application/json   # last
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$FN" \
    -H 'Content-Type: application/json' \
    -H "ce-id: local-$slug-$(date +%s)" -H 'ce-specversion: 1.0' \
    -H 'ce-type: google.cloud.storage.object.v1.finalized' \
    -H "ce-source: //storage.googleapis.com/projects/_/buckets/$BUCKET" \
    -H "ce-subject: objects/matches/$slug/meta.json" \
    -d "{\"bucket\":\"$BUCKET\",\"name\":\"matches/$slug/meta.json\"}")
  echo "  on-match-upload -> HTTP $code"
done
