#!/usr/bin/env bash
# Upload media/ matches to the GCP media bucket as matches/<slug>/{video.mp4,events.json,meta.json},
# meta.json LAST: its "finalized" event triggers the on-match-upload function (Eventarc), which
# registers the match through the api.
# Usage: scripts/upload-matches-gcp.sh [slug ...]      (default: every match in media/stats/processed)
#        FORCE=1 ...   re-upload video/events even if they already exist (meta.json is always re-uploaded)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VID="$ROOT/media/videos"; STATS="$ROOT/media/stats/processed"
BUCKET="${BUCKET:-$("$ROOT/scripts/tf.sh" output -raw media_bucket)}"
[ -n "$BUCKET" ] || { echo "no media bucket (scripts/tf.sh apply first, or set BUCKET)" >&2; exit 1; }
CLOBBER=(--no-clobber); [ -n "${FORCE:-}" ] && CLOBBER=()

SLUGS=("$@")
if [ ${#SLUGS[@]} -eq 0 ]; then
  for meta in "$STATS"/*/meta.json; do SLUGS+=("$(basename "$(dirname "$meta")")"); done
fi

for slug in "${SLUGS[@]}"; do
  meta="$STATS/$slug/meta.json"
  [ -f "$meta" ] || { echo "skip $slug: no $meta"; continue; }
  [ -f "$VID/$slug.mp4" ] || { echo "skip $slug: no video"; continue; }
  dst="gs://$BUCKET/matches/$slug"
  echo "uploading $slug -> $dst/"
  gcloud storage cp "${CLOBBER[@]}" --content-type=video/mp4 "$VID/$slug.mp4" "$dst/video.mp4"
  gcloud storage cp "${CLOBBER[@]}" --content-type=application/json "$STATS/$slug/events.json" "$dst/events.json"
  gcloud storage cp --content-type=application/json "$meta" "$dst/meta.json"   # last: fires on-match-upload
done
echo "done; check: gcloud functions logs read ninetyplus-fn-on-match-upload --region europe-west1 --limit 20"
