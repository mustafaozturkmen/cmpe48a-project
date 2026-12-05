#!/usr/bin/env bash
# Build the 4 GKE images and push them to Artifact Registry (ninetyplus-images).
# Usage: scripts/build-push.sh [service ...]     (default: api live-stats video-edge frontend)
# Tag = git short sha (+ "-dirty" if the tree has uncommitted changes); also tagged "latest".
# Registry: $REGISTRY, else the Terraform output artifact_registry, else built from gcloud's project.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REGION="${REGION:-europe-west1}"

if [ -z "${REGISTRY:-}" ]; then
  REGISTRY="$("$ROOT/scripts/tf.sh" output -raw artifact_registry 2>/dev/null || true)"
fi
if [ -z "$REGISTRY" ]; then
  PROJECT="$(gcloud config get-value project 2>/dev/null)"
  [ -n "$PROJECT" ] || { echo "no gcloud project set" >&2; exit 1; }
  REGISTRY="$REGION-docker.pkg.dev/$PROJECT/ninetyplus-images"
fi
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short HEAD)}"
if [ -z "${TAG_NO_DIRTY:-}" ] && [ -n "$(git -C "$ROOT" status --porcelain -- app)" ]; then
  TAG="$TAG-dirty"
fi

gcloud auth configure-docker "${REGISTRY%%/*}" --quiet >/dev/null

SERVICES=("$@")
[ ${#SERVICES[@]} -gt 0 ] || SERVICES=(api live-stats video-edge frontend)
for svc in "${SERVICES[@]}"; do
  [ -f "$ROOT/app/$svc/Dockerfile" ] || { echo "unknown service: $svc" >&2; exit 1; }
  img="$REGISTRY/$svc"
  echo "==> $svc -> $img:$TAG"
  # GKE nodes are amd64; build for it explicitly.
  docker build --platform linux/amd64 -t "$img:$TAG" -t "$img:latest" "$ROOT/app/$svc"
  docker push "$img:$TAG"
  docker push "$img:latest"
done

mkdir -p "$ROOT/.build"
echo "$TAG" > "$ROOT/.build/image-tag"   # deploy-gcp.sh uses this tag by default
echo "pushed tag $TAG"
