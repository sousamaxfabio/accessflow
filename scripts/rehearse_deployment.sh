#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="${1:-deployment-evidence}"
mkdir -p "$output_dir"
output_dir="$(cd "$output_dir" && pwd)"
project="accessflow-rehearsal-$$-$(python3 -c 'import secrets; print(secrets.token_hex(4))')"

export REHEARSAL_DB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export REHEARSAL_REVIEWER_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export REHEARSAL_AUDITOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export REHEARSAL_JWT_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
compose=(docker compose --env-file /dev/null --file "$root/deployment/compose.rehearsal.yml" --project-name "$project")
backup=""

cleanup() {
  result=$?
  trap - EXIT
  if [[ "$result" != 0 ]]; then
    "${compose[@]}" logs --no-color api db >&2 || true
  fi
  # The randomly named Compose project and volume belong to this rehearsal.
  "${compose[@]}" down --volumes || result=1
  if [[ -n "$backup" ]]; then
    rm -f -- "$backup" || result=1
  fi
  exit "$result"
}
trap cleanup EXIT

"${compose[@]}" up --detach --build
address="$("${compose[@]}" port api 8000)"
base_url="http://$address"
report="$output_dir/probes.tsv"
printf 'phase\tprobe\tstatus\n' > "$report"

wait_for_readiness() {
  curl --noproxy '*' --fail --silent --show-error --retry 20 --retry-all-errors \
    --retry-delay 1 --retry-max-time 30 --max-time 5 "$base_url/ready" > /dev/null
}

probe() {
  local phase=$1 path=$2 expected=$3 status
  status="$(curl --noproxy '*' --silent --show-error --max-time 8 \
    --header "X-Request-ID: $project-$phase-${path#/}" \
    --output /dev/null --write-out '%{http_code}' "$base_url$path")"
  printf '%s\t%s\t%s\n' "$phase" "$path" "$status" | tee -a "$report"
  [[ "$status" == "$expected" ]]
}

wait_for_readiness
probe deployed /ready 200

"${compose[@]}" stop db
probe incident /health 200
probe incident /ready 503

"${compose[@]}" exec -T api python -m scripts.ops_assistant \
  --live 'The API is reachable but readiness returns HTTP 503. What should I check?' \
  | tee "$output_dir/assistant-incident.json"
python3 -c '
import json, sys

report = json.load(sys.stdin)
assert report["status"] == "grounded"
assert report["citation"].endswith("#liveness-and-readiness-incident")
assert report["mcp_observation"] == {"health": 200, "ready": 503}
' < "$output_dir/assistant-incident.json"

"${compose[@]}" start db
wait_for_readiness
probe recovered /ready 200

# Create a fictional request through the API so both request and audit rows exist.
curl --noproxy '*' --fail --silent --show-error --max-time 10 \
  --header 'Content-Type: application/json' \
  --data '{"event_id":"backup-demo-001","employee_id":"EMP-9001","employee_name":"Fictional Employee","department":"engineering","action":"onboard","target_role":"automation_engineer","requested_by":"demo@example.test","reason":"Verify PostgreSQL backup and restore"}' \
  "$base_url/access-requests" > /dev/null

backup="$(mktemp)"
"${compose[@]}" exec -T db pg_dump -U accessflow -d accessflow --format=custom --no-owner --no-acl > "$backup"
test -s "$backup"
"${compose[@]}" exec -T db createdb -U accessflow accessflow_restore
"${compose[@]}" exec -T db pg_restore -U accessflow -d accessflow_restore --exit-on-error --no-owner --no-acl < "$backup"

snapshot() {
  "${compose[@]}" exec -T db psql -X -U accessflow -d "$1" -v ON_ERROR_STOP=1 -At <<'SQL'
SELECT r.status || '|' || string_agg(e.event_type, ',' ORDER BY e.id)
FROM access_requests r
JOIN audit_events e ON e.request_id = r.id
WHERE r.event_id = 'backup-demo-001'
GROUP BY r.id, r.status;
SQL
}

source_state="$(snapshot accessflow)"
restored_state="$(snapshot accessflow_restore)"
[[ "$source_state" = 'pending_approval|request_submitted,policy_evaluated,approval_requested' ]]
[[ "$restored_state" = "$source_state" ]]
printf 'source\t%s\nrestored\t%s\n' "$source_state" "$restored_state" |
  tee "$output_dir/backup-restore.tsv"

# Extract only this rehearsal's explicitly identified /ready request events.
"${compose[@]}" logs --no-color --no-log-prefix api |
  python3 -c '
import json, sys

project, output = sys.argv[1:]
expected = {"deployed": 200, "incident": 503, "recovered": 200}
request_ids = {f"{project}-{phase}-ready": phase for phase in expected}
found = {}
for line in sys.stdin:
    try:
        record = json.loads(line)
    except ValueError:
        continue
    if isinstance(record, dict) and record.get("request_id") in request_ids:
        phase = request_ids[record["request_id"]]
        if record.get("path") == "/ready" and record.get("status_code") == expected[phase]:
            found[phase] = record
if set(found) != set(expected):
    raise SystemExit("Missing expected correlated readiness logs.")
with open(output, "w", encoding="utf-8") as evidence:
    for phase in expected:
        evidence.write(json.dumps(found[phase]) + "\n")
' "$project" "$output_dir/readiness-logs.jsonl"

printf 'Deployment, outage, and recovery verified. Evidence: %s\n' "$output_dir"
