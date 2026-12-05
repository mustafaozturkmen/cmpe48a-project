#!/usr/bin/env bash
# Deploy the 4 GKE services after `scripts/tf.sh apply` and `scripts/build-push.sh`.
#   1. kubectl credentials for the cluster (from the Terraform outputs)
#   2. Secret ninetyplus-secrets from the Terraform outputs (never written into the repo)
#   3. kubectl apply -k of an overlay that points the images at Artifact Registry:<tag>
#   4. waits for the rollouts, then for the Ingress IP and the load balancer health
# Usage: scripts/deploy-gcp.sh            (tag: $TAG, else .build/image-tag from build-push.sh, else git sha)
#        NO_WAIT_LB=1 scripts/deploy-gcp.sh   skip the (5-10 min) wait for the load balancer
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NS=ninetyplus
umask 077

echo "==> reading Terraform outputs"
TF_JSON="$("$ROOT/scripts/tf.sh" output -json)"
tfo() { jq -er --arg k "$1" '.[$k].value // empty' <<<"$TF_JSON" 2>/dev/null || true; }

CLUSTER="$(tfo gke_cluster)"
REGISTRY="$(tfo artifact_registry)"
[ -n "$CLUSTER" ] && [ -n "$REGISTRY" ] || { echo "Terraform outputs missing: run scripts/tf.sh apply first" >&2; exit 1; }
# Newer outputs (gke_zone/project_id/database_url) fall back to older ones if the state predates them.
CREDS_CMD="$(tfo gke_get_credentials)"
ZONE="$(tfo gke_zone)";       [ -n "$ZONE" ]    || ZONE="$(sed -E 's/.*--zone ([^ ]+).*/\1/' <<<"$CREDS_CMD")"
PROJECT="$(tfo project_id)";  [ -n "$PROJECT" ] || PROJECT="$(sed -E 's/.*--project ([^ ]+).*/\1/' <<<"$CREDS_CMD")"
DATABASE_URL="$(tfo database_url)"
if [ -z "$DATABASE_URL" ]; then
  DATABASE_URL="postgresql+psycopg://ninetyplus:$(tfo db_password)@$(tfo db_private_ip):5432/ninetyplus"
fi

TAG="${TAG:-$(cat "$ROOT/.build/image-tag" 2>/dev/null || git -C "$ROOT" rev-parse --short HEAD)}"

echo "==> cluster credentials ($CLUSTER, $ZONE)"
gcloud container clusters get-credentials "$CLUSTER" --zone "$ZONE" --project "$PROJECT"
CTX="$(kubectl config current-context)"
case "$CTX" in *"$CLUSTER"*) ;; *) echo "unexpected kube context $CTX" >&2; exit 1 ;; esac

echo "==> namespace + secret ninetyplus-secrets"
kubectl apply -f "$ROOT/k8s/namespace.yaml"
ENV_FILE="$(mktemp)"; trap 'rm -f "$ENV_FILE"' EXIT
{
  echo "DATABASE_URL=$DATABASE_URL"
  echo "JWT_SECRET=$(tfo jwt_secret)"
  echo "WATCH_TOKEN_SECRET=$(tfo watch_token_secret)"
  echo "INTERNAL_SECRET=$(tfo internal_secret)"
} > "$ENV_FILE"
if grep -qE '^[A-Z_]+=$' "$ENV_FILE"; then echo "a secret output is empty" >&2; exit 1; fi
kubectl -n "$NS" create secret generic ninetyplus-secrets --from-env-file="$ENV_FILE" \
  --dry-run=client -o yaml | kubectl apply -f -
# Pods only read env at start: a hash of the secret in the pod template rolls them when it changes.
SECRET_HASH="$(sha256sum "$ENV_FILE" | cut -c1-16)"

echo "==> manifests (images $REGISTRY/*:$TAG)"
OVERLAY="$ROOT/.build/k8s-gcp"   # .build/ is gitignored: the registry path holds the project id
mkdir -p "$OVERLAY"
{
  echo "apiVersion: kustomize.config.k8s.io/v1beta1"
  echo "kind: Kustomization"
  echo "resources: [../../k8s]"
  echo "patches:"
  for d in api live-stats video-edge frontend; do
    cat <<YAML
- target: {kind: Deployment, name: $d}
  patch: |-
    - op: add
      path: /spec/template/metadata/annotations
      value: {ninetyplus/secrets-hash: "$SECRET_HASH"}
YAML
  done
  echo "images:"
  for svc in api live-stats video-edge frontend; do
    printf -- '- name: ninetyplus-%s\n  newName: %s/%s\n  newTag: "%s"\n' "$svc" "$REGISTRY" "$svc" "$TAG"
  done
} > "$OVERLAY/kustomization.yaml"
kubectl apply -k "$OVERLAY"

echo "==> waiting for rollouts"
for d in api live-stats video-edge frontend; do
  kubectl -n "$NS" rollout status "deployment/$d" --timeout=300s
done
kubectl -n "$NS" get pods -o wide
kubectl -n "$NS" get hpa

echo "==> Ingress"
IP=""
for _ in $(seq 1 60); do
  IP="$(kubectl -n "$NS" get ingress ninetyplus-ingress -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)"
  [ -n "$IP" ] && break
  sleep 10
done
[ -n "$IP" ] || { echo "Ingress has no IP yet: kubectl -n $NS describe ingress ninetyplus-ingress" >&2; exit 1; }
if [ -z "${NO_WAIT_LB:-}" ]; then
  echo "waiting for the load balancer (first deploy takes ~5-10 min)"
  for _ in $(seq 1 90); do
    if curl -fsS -m 5 -o /dev/null "http://$IP/api/healthz" 2>/dev/null; then echo "healthy"; break; fi
    sleep 10
  done
fi
echo
echo "90+ is at: http://$IP/"
echo "  api:   http://$IP/api/healthz"
echo "  stats: http://$IP/stats/healthz"
echo "next: scripts/upload-matches-gcp.sh, then scripts/start-now.sh gcp"
