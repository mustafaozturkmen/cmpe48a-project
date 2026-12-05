#!/usr/bin/env bash
# Run Terraform in infra/terraform with a short-lived token from the active gcloud login
# (no application-default credentials needed). Usage: scripts/tf.sh plan | apply | destroy ...
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export GOOGLE_OAUTH_ACCESS_TOKEN="$(gcloud auth print-access-token)"
if [ "${1:-}" = "init" ]; then
  shift
  exec terraform -chdir="$ROOT/infra/terraform" init -backend-config=backend.hcl "$@"
fi
exec terraform -chdir="$ROOT/infra/terraform" "$@"
