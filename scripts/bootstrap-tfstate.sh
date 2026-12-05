#!/usr/bin/env bash
# One-time: create the GCS bucket that holds the Terraform state.
# It lives outside Terraform on purpose (Terraform can't store its state in a bucket it creates itself).
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-europe-west1}"
PREFIX="${PREFIX:-ninetyplus}"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
BUCKET="${PREFIX}-tfstate-${PROJECT_NUMBER}"

if gcloud storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1; then
  echo "State bucket gs://${BUCKET} already exists."
else
  gcloud storage buckets create "gs://${BUCKET}" \
    --project="$PROJECT_ID" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
  gcloud storage buckets update "gs://${BUCKET}" --versioning \
    --update-labels="project=${PREFIX},managed-by=bootstrap-script,component=tfstate"
  echo "Created gs://${BUCKET}"
fi
echo "bucket = \"${BUCKET}\"" > "$(dirname "$0")/../infra/terraform/backend.hcl"
echo "Wrote infra/terraform/backend.hcl"
