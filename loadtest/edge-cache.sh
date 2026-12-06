#!/usr/bin/env bash
# Turn the video-edge segment cache on/off through the normal deploy path (experiment 3).
#   loadtest/edge-cache.sh off|on        edits k8s/video-edge.yaml (EDGE_CACHE), redeploys with the
#                                        image tag that is live now, waits for the rollout
#   loadtest/edge-cache.sh status        value in the repo and in the live Deployment
# Commit k8s/video-edge.yaml after each switch (and leave it "on" at the end).
# The video-edge image must support EDGE_CACHE (built from a commit that has it): if the live image
# is older, run scripts/build-push.sh && scripts/deploy-gcp.sh once first.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
YAML="$ROOT/k8s/video-edge.yaml"
want="${1:-status}"
live() { kubectl -n ninetyplus get deploy video-edge -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="EDGE_CACHE")].value}' 2>/dev/null || true; }
if [ "$want" = status ]; then
  echo "repo: $(grep -o 'name: EDGE_CACHE, value: "[a-z]*"' "$YAML")"
  l="$(live)"; echo "live: ${l:-unset (image default: on)}"
  exit 0
fi
case "$want" in on|off) ;; *) echo "usage: $0 on|off|status" >&2; exit 2 ;; esac
sed -i -E "s/(name: EDGE_CACHE, value: )\"[a-z]+\"/\1\"$want\"/" "$YAML"
grep -q "name: EDGE_CACHE, value: \"$want\"" "$YAML" || { echo "could not set EDGE_CACHE in $YAML" >&2; exit 1; }
TAG="${TAG:-$(kubectl -n ninetyplus get deploy api -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://')}"
[ -n "$TAG" ] || { echo "could not read the live image tag" >&2; exit 1; }
echo "==> EDGE_CACHE=$want, deploying tag $TAG"
TAG="$TAG" NO_WAIT_LB=1 "$ROOT/scripts/deploy-gcp.sh"
echo "==> live EDGE_CACHE=$(live). Check: python3 loadtest/run.py verify-cache --target gcp"
echo "    then commit: git add k8s/video-edge.yaml && git commit -m 'chore: turn the edge cache $want'"
