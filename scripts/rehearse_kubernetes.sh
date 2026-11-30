#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cluster="${1:-accessflow}"
output_dir="${2:-kubernetes-evidence}"
context="kind-$cluster"
namespace="accessflow-lab-$(python3 -c 'import secrets; print(secrets.token_hex(5))')"
image="accessflow:$namespace"

kind get clusters | grep -Fxq "$cluster" || {
  printf 'Create the named local kind cluster before running this rehearsal.\n' >&2
  exit 1
}
mkdir -p "$output_dir"
k() { kubectl --context "$context" --namespace "$namespace" "$@"; }
kubectl --context "$context" create namespace "$namespace"

cleanup() {
  result=$?
  trap - EXIT
  if [[ "$result" != 0 ]]; then
    k get pods,deployments,services >&2 || true
    k get events >&2 || true
    k logs deployment/accessflow --tail=15 >&2 || true
  fi
  kubectl --context "$context" delete namespace "$namespace" --wait=false || result=1
  exit "$result"
}
trap cleanup EXIT

docker build --tag "$image" "$root"
kind load docker-image "$image" --name "$cluster"

k create secret generic accessflow-lab-secrets \
  --from-literal=ACCESSFLOW_APPROVAL_API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
  --from-literal=ACCESSFLOW_AUDITOR_API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
  --from-literal=ACCESSFLOW_JWT_SIGNING_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
k apply -f "$root/deployment/kubernetes/config.yaml" -f "$root/deployment/kubernetes/service.yaml"
k set image --local -f "$root/deployment/kubernetes/deployment.yaml" api="$image" -o yaml |
  k apply -f -

probe() {
  local phase=$1
  k run "probe-$phase" --image="$image" --image-pull-policy=Never \
    --restart=Never --attach --rm --quiet \
    --overrides='{"spec":{"automountServiceAccountToken":false}}' --command -- \
    python -c '
import json, sys
from urllib.request import urlopen

with urlopen("http://accessflow:8000/ready", timeout=10) as response:
    body = json.load(response)
    assert response.status == 200 and body == {"status": "ready"}
    print(f"{sys.argv[1]}: Service /ready returned {response.status}")
' "$phase" | tee -a "$output_dir/service-probes.txt"
}

report="$output_dir/service-probes.txt"
: > "$report"
k rollout status deployment/accessflow --timeout=120s
probe baseline

k patch deployment accessflow --type=json -p \
  '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/missing-readiness"}]'

if k rollout status deployment/accessflow --timeout=20s > "$output_dir/failed-rollout.txt" 2>&1; then
  printf 'The bad readiness rollout unexpectedly succeeded.\n' >&2
  exit 1
fi
k get pods -l app=accessflow -o wide | tee "$output_dir/pods-during-rollout.txt"
k get events --field-selector reason=Unhealthy | tee "$output_dir/readiness-events.txt"
grep -qi 'readiness probe failed.*404' "$output_dir/readiness-events.txt"
probe during-failure

k rollout undo deployment/accessflow
k rollout status deployment/accessflow --timeout=120s
[[ "$(k get deployment accessflow -o jsonpath='{.spec.template.spec.containers[0].readinessProbe.httpGet.path}')" = /ready ]]
probe after-rollback
printf 'Rollout, blocked revision, and rollback verified. Evidence: %s\n' "$output_dir"
