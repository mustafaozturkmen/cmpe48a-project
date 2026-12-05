#!/usr/bin/env bash
# Create 2 live broadcasts right now.
# Usage: scripts/start-now.sh                 local stack (http://localhost:8080, secret from local/.env)
#        scripts/start-now.sh gcp             GKE Ingress (IP + secret from the Terraform outputs)
#        scripts/start-now.sh <base_url>      any deployment; secret from $INTERNAL_SECRET, local/.env or Terraform
# BASE_URL / INTERNAL_SECRET env vars override.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARG="${1:-${BASE_URL:-http://localhost:8080}}"
SECRET="${INTERNAL_SECRET:-}"

if [ "$ARG" = gcp ]; then
  TF_JSON="$("$ROOT/scripts/tf.sh" output -json)"
  BASE="http://$(jq -r '.ingress_ip.value' <<<"$TF_JSON")"
  [ -n "$SECRET" ] || SECRET="$(jq -r '.internal_secret.value' <<<"$TF_JSON")"
else
  BASE="$ARG"
  case "$BASE" in
    http://localhost*|http://127.0.0.1*)
      [ -n "$SECRET" ] || SECRET="$(grep '^INTERNAL_SECRET=' "$ROOT/local/.env" | cut -d= -f2-)" ;;
    *)
      [ -n "$SECRET" ] || SECRET="$("$ROOT/scripts/tf.sh" output -raw internal_secret)" ;;
  esac
fi
curl -fsS -X POST --data "" -H "X-Internal-Secret: $SECRET" "${BASE%/}/api/internal/broadcasts/start-now"
echo
