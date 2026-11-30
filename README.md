# AccessFlow

AccessFlow is a policy-driven SaaS access orchestrator for employee onboarding,
role changes, and offboarding. It combines FastAPI, Pydantic, PostgreSQL,
SQLAlchemy, Alembic, HTTPX, n8n, Docker, and a read-only MCP server.

The project demonstrates the work commonly found across IT operations,
automation, identity and access management, backend integration, and support
engineering roles without connecting to real company accounts.

## Problem

Access requests handled through messages and spreadsheets create delays,
duplicate work, excessive permissions, retained access after offboarding, and
incomplete audit records.

AccessFlow replaces that informal process with a controlled pipeline:

1. Validate and normalize the incoming request.
2. Calculate access from an explicit RBAC policy.
3. Suppress duplicate webhook events.
4. Pause sensitive access for human approval.
5. Simulate changes through isolated SaaS adapters.
6. Persist every request, decision, result, and audit event.
7. Expose selected read-only information through MCP.
8. Query GitHub organization membership through a resilient read-only API
   integration.

## Architecture

```mermaid
flowchart LR
    Request --> n8n
    n8n --> FastAPI
    FastAPI --> Validation
    Validation --> RBAC
    RBAC -->|standard| Adapters
    RBAC -->|sensitive| Approval
    Approval -->|approved| Adapters
    Approval -->|rejected| Audit
    Adapters --> PostgreSQL
    FastAPI -->|read-only| GitHub[GitHub REST API]
    PostgreSQL --> MCP[Read-only MCP]
```

See [the architecture document](docs/architecture.md) for trust boundaries and
the state machine.

## Key capabilities

- Strict Pydantic models reject malformed and system-controlled input.
- Default-deny RBAC covers five employee roles and four applications.
- Sensitive grants derive approval automatically from policy metadata.
- Short-lived JWT bearer tokens separate authentication from permission-based authorization.
- Reviewer identity is derived from verified token claims rather than request data.
- Unique `event_id` values provide database-enforced idempotency.
- Human decisions record reviewer identity and justification.
- Simulated Google Workspace, Slack, Notion, and GitHub adapters are safe by
  design and never change real accounts.
- Ordered audit events make each state transition explainable.
- PostgreSQL is used in Docker; SQLite provides a lightweight local mode.
- Alembic manages the database schema.
- n8n workflow exports provide intake, retry, fallback, and decision routing.
- MCP tools are intentionally read-only.
- The async GitHub directory client supports optional bearer authentication,
  pagination, timeouts, retries, rate-limit handling, and validated responses.
- Structured JSON logs include request correlation IDs and durations.
- Ruff enforces linting and formatting locally and in GitHub Actions.
- GitHub Actions checks code quality, compiles the code, applies the migration,
  and runs tests. It then builds the Docker image and verifies a live HTTP
  response from the container.

## Role examples

| Role | Notable access | Approval |
|---|---|---|
| Support Engineer | Support channels and knowledge base | No |
| Automation Engineer | GitHub write on automation repositories | Yes |
| Operations Manager | Private incident channels | Yes |
| Finance Analyst | Private finance resources | Yes |
| HR Specialist | Private employee resources | Yes |

The complete matrix and reasoning are in
[`docs/rbac-policy.md`](docs/rbac-policy.md).

## Quick start: local mode

```powershell
py -V:3.13 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
$env:ACCESSFLOW_DATABASE_URL = "sqlite:///./accessflow.db"
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Open [Swagger UI](http://127.0.0.1:8000/docs).

### Run the approval demo

With the local API running, open a second terminal, activate the same Python
environment, and run this from the repository root:

```powershell
python -m scripts.demo_approval
```

Use `--port 8001` if the local API is listening on port 8001. The demo uses
the reviewer and auditor credentials from the same environment or `.env` file
as the API. It prints status codes and audit event names without printing
credentials or tokens.

Each run creates a new fictional request in the local database and checks that
anonymous approval returns `401`, auditor approval returns `403`, reviewer
approval returns `200`, and a repeat decision returns `409`. It also checks
that the auditor can read the recorded decision. Provisioning is simulated.

## Quick start: Docker and PostgreSQL

```powershell
docker compose up --build
```

The API is available at `http://localhost:8000` and n8n at
`http://localhost:5680`. Copy `.env.example` to `.env` and set private
`POSTGRES_PASSWORD` and `N8N_ENCRYPTION_KEY` values before using the Compose
configuration beyond local demonstration.

## Example: automatic low-risk access

```json
{
  "event_id": "demo-support-001",
  "employee_id": "EMP-2001",
  "employee_name": "Alice Morgan",
  "department": "support",
  "action": "onboard",
  "target_role": "support_engineer",
  "requested_by": "manager@example.test",
  "reason": "New support employee starting on Monday"
}
```

The request completes through the simulated adapters without human approval.

## Example: sensitive access

Submit the same request shape with `target_role` set to
`automation_engineer`. The API returns `pending_approval`.

First exchange the reviewer client credentials for a short-lived JWT:

```powershell
$token = (
  Invoke-RestMethod `
    -Method Post `
    -Uri "http://127.0.0.1:8000/auth/token" `
    -ContentType "application/x-www-form-urlencoded" `
    -Body @{
      grant_type = "client_credentials"
      client_id = "accessflow-reviewer"
      client_secret = "local-development-only"
    }
).access_token
```

Send the decision using the bearer token:

```powershell
$headers = @{
  Authorization = "Bearer $token"
}

$body = @{
  decision = "approve"
  comments = "Manager and security approval confirmed"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/access-requests/<request-id>/decision" `
  -ContentType "application/json" `
  -Headers $headers `
  -Body $body
```

AccessFlow derives the reviewer identity from the verified JWT rather than
trusting a user-supplied `reviewer` field. See
[`docs/authentication.md`](docs/authentication.md) for the complete security
model.


## Example: GitHub directory integration

List the members that GitHub makes visible for an organization:

```text
GET /integrations/github/organizations/octokit/members
```

The integration supports public unauthenticated requests. Configure the
optional `ACCESSFLOW_GITHUB_TOKEN` value for authenticated requests; never
commit a real token. See
[`docs/github-integration.md`](docs/github-integration.md) for pagination,
retry, timeout, rate-limit, and error-mapping behaviour.

## API surface

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| GET | `/ready` | Check database readiness. Returns `503` if the database is unavailable. |
| POST | `/auth/token` | Exchange client credentials for a short-lived JWT |
| GET | `/access-requests/pending` | List pending approvals; requires `pending:read` |
| POST | `/access-requests/{id}/decision` | Approve or reject access; requires `approval:write` |
| GET | `/access-requests/{id}/audit` | Read audit history; requires `audit:read` |s
| POST | `/access-requests` | Validate and submit a request |
| GET | `/access-requests/pending` | List pending approvals |
| GET | `/access-requests/{id}` | Read one request and outcome |
| POST | `/access-requests/{id}/decision` | Approve or reject sensitive access |
| GET | `/access-requests/{id}/audit` | Read ordered audit history |
| GET | `/policies/{role}` | Explain one RBAC policy |
| GET | `/integrations/github/organizations/{organization}/members` | List validated GitHub organization members |

## MCP

The MCP server uses the official Python SDK v2 and exposes:

- `get_service_readiness`
- `get_access_request`
- `list_pending_approvals`
- `explain_role_access`
- `accessflow://policies/{role}` resource

Run it with:

```powershell
python mcp_server.py
```

To run it against the Compose PostgreSQL database:

```powershell
docker compose --profile mcp up --build
```

This exposes the MCP Streamable HTTP endpoint at
`http://localhost:8001/mcp`. Without the environment override,
`python mcp_server.py` continues to use local stdio transport.

For interactive inspection:

```powershell
mcp dev mcp_server.py
```

No MCP operation can approve requests or alter access. See
[`docs/security.md`](docs/security.md).

### Read-only operations assistant

The assistant searches approved sections of the local troubleshooting runbook.
It returns a citation and separates its guidance from any observed HTTP status.
Try it from the repository root:

```powershell
python -m scripts.ops_assistant "The API is reachable but readiness returns HTTP 503. What should I check?"
```

Add `--live` to allow the predefined MCP tool to read `/health` and `/ready`
from the local API on port 8000. Set `ACCESSFLOW_OPS_API_PORT` if using another
local port. The assistant calls the MCP server through the SDK's in-process
transport. It cannot issue approval or deployment actions.

The default works without an AI provider. With a valid `OPENAI_API_KEY`,
`--model <model-id>` opts into remote section selection using structured
outputs. This sends the question and matched runbook excerpts to the provider.
Use public or fictional data. The model can select one retrieved section or
abstain. The application renders the corresponding approved guidance and
validates the selection. Backend errors yield an insufficient-evidence result.
Automated tests use a simulated model response.

GitHub runs the assistant during the rehearsal's real PostgreSQL outage and
includes `assistant-incident.json` in the deployment evidence artifact.

## n8n

Import the JSON files in [`n8n-workflows`](n8n-workflows):

- `accessflow-intake.json`
- `accessflow-approval-decision.json`

The workflows expect the API hostname `api` when n8n shares its Docker network.
Change the URL to `host.docker.internal:8000` when n8n runs in a separate local
container on Windows.

Call the approval webhook with the caller's own `Authorization: Bearer <token>`
header and a JSON body containing `request_id`, `decision`, and `comments`.
The workflow forwards the credential to AccessFlow and returns the API status
and body. Use HTTPS outside a local lab and keep execution data saving disabled
for this workflow because its input includes a bearer token.

## Tests

### Kubernetes rollout and rollback lab

The [Kubernetes manifests](deployment/kubernetes/) run AccessFlow in a
disposable kind namespace. The lab verifies the Service from inside the
cluster, changes the readiness path to a missing route, captures the
resulting `404` probe events, and rolls back the Deployment. A healthy Pod
continues serving during the deliberately blocked rollout. GitHub Actions
saves the probe results, Pod snapshot, rollout log, and events as
`accessflow-kubernetes-evidence`.

To reproduce on Linux or WSL with Docker, kind, kubectl, and Python 3:

```bash
kind create cluster --name accessflow
bash scripts/rehearse_kubernetes.sh accessflow
```

The script scopes all changes to its temporary namespace and deletes that
namespace on exit. The Service is cluster-internal. SQLite uses an
`emptyDir` volume, so this rehearsal has no persistent customer data.
The lab generates disposable secrets at runtime. A production deployment
would use managed persistent storage and its own secret management.

### Deployment and incident recovery rehearsal

The GitHub Actions deployment job runs the API and PostgreSQL in Docker
Compose using disposable credentials and a temporary project volume. It runs
Alembic before startup, checks `/ready`, stops PostgreSQL, verifies that
`/health` stays at `200` while `/ready` reports `503`, then restarts PostgreSQL
and verifies `/ready` returns to `200`. The job checks the structured logs using
the probe request IDs and uploads the results as `accessflow-deployment-evidence`.

The same job creates one fictional access request, exports a custom-format
PostgreSQL backup, restores it into a separate empty database, and compares
the request status and ordered audit events. The uploaded
`backup-restore.tsv` contains the comparison. The temporary dump is removed
after the rehearsal. The source database is never replaced by the restore.

To reproduce on Linux or WSL with Docker Compose, Python 3, and curl:

```bash
bash scripts/rehearse_deployment.sh /tmp/accessflow-deployment-evidence
```

The script tears down only its own temporary Compose project at exit. This is
a local cloud deployment rehearsal, also verified in CI. No Azure resources
are provisioned by the repository.

**Azure mapping:** Run the API image in Azure Container Apps and use Azure
Database for PostgreSQL for data. Supply the connection string and signing
secrets through secret references. Route HTTPS ingress to container port
8000, use `/health` for liveness and `/ready` for readiness, and run migrations
as a controlled release step. For production, validate TLS to PostgreSQL and
scope database and registry access. [Health probes](https://learn.microsoft.com/en-us/azure/container-apps/health-probes)

**Triage order:** Check revision or container status, then ingress and the
target port, then compare liveness with readiness. Use the request ID to
locate the failed request in application logs. If a new revision causes the
incident, route traffic back to a healthy revision after confirming database
schema compatibility. This lab verifies database recovery. Azure revision
rollback is documented here as the cloud counterpart.
[Revision management](https://learn.microsoft.com/en-us/azure/container-apps/revisions)

### Microsoft identity operations lab

The PowerShell lab uses fictional identity snapshots to plan employee
onboarding, role changes, and offboarding. Run it with PowerShell 7 from the
repository root:

```powershell
pwsh -NoProfile -File identity-lab/Plan-IdentityChanges.ps1
```

| Case | What the plan proposes |
|---|---|
| Joiner | Create a disabled account, add the support groups, then enable sign-in. |
| Mover | Remove old support access, keep the shared staff group, and flag the restricted finance addition for review. |
| Leaver | Flag the case for review. Propose disabling sign-in before removing managed groups. |
| No change | Leave memberships as they are when they already match the policy. |

The planner lists memberships outside its scope for manual follow-up. Each
record includes the policy version, reasons for review, and a count of proposed
actions. Use `-InputPath` to try another JSON file with the same shape as
[the demo data](identity-lab/demo-requests.json).

The lab uses no tenant, credentials, or Graph calls. The audit output records
the plan with `changes_applied: false`. Production operators would also validate
the HR event, review out-of-scope access, and handle session revocation and
retention before closing an offboarding case. The Actions job runs
`identity-lab/Test-IdentityLab.ps1` and uploads the demo output.

### Customer onboarding demo

AccessFlow includes a fictional customer go-live rehearsal. The delivery
pipeline checks that the container responds and runs the approval demo against
that same container. The demo verifies that the reviewer can approve, the
auditor can read the audit history, and unauthorized callers cannot approve.

Open the **Actions** run summary for the English and Spanish handoff. It shows
the technical outcome and the next action for a successful or blocked launch
review. The `accessflow-container-check` artifact contains the handoff and any
available supporting outputs. If the Python checks fail, the container job is
skipped and the Python job log identifies the blocker.

The report covers a simulated launch using fictional data. It provides
technical evidence for human review before go-live.

### Local and CI checks

On pushes and pull requests, the Docker job waits for the Python checks.
It builds the image, verifies the configured non-root user, starts the API
with temporary SQLite storage, and checks `GET /health`. It uploads the
response, image ID, and permission checks alongside the bilingual handoff.
If the check fails, open the failing step and the container logs in the run.

Tags beginning with `v` also package the tested image as an Actions artifact.
After downloading and extracting the artifact ZIP, import the image with
`docker load -i accessflow-image.tar.gz`. The archive retains the tag
`accessflow:<commit-sha>` shown in the Actions run. This workflow builds and
packages the image for delivery. Deployment is a separate operation.

```powershell
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
```

The suite covers validation, trust boundaries, RBAC completeness, JWT creation and validation, token expiry, client authentication, permission enforcement, 401 and 403 responses, authenticated approval identity, idempotency, approval state transitions, rejection, audit history, offboarding, adapters, API behaviour, MCP query validation, GitHub authentication headers, pagination, retries, timeouts, rate limits, and mocked external failures.

## Verified portfolio release

The [release page](https://github.com/sousamaxfabio/accessflow/releases) provides
the tested Linux image archive and `SHA256SUMS`. Verify the archive with
`sha256sum -c SHA256SUMS` on Linux, or compare the output of
`Get-FileHash accessflow-image.tar.gz -Algorithm SHA256` on Windows.
Then run `docker load -i accessflow-image.tar.gz`. Substitute the image tag
from the release notes into this loopback-only demo command:

```bash
docker run --rm -p 127.0.0.1:8000:8000 -e ACCESSFLOW_DATABASE_URL=sqlite:////tmp/accessflow.db accessflow:REPLACE_WITH_COMMIT_SHA
```

Visit [the local readiness endpoint](http://127.0.0.1:8000/ready). The release
job independently loads the archive and verifies readiness on a clean runner
before publishing it. The demo uses disposable data and local credentials.

To publish a new portfolio version, update the API version and
`deployment/release-version.txt`. Include `[portfolio release]` in the
commit message of the push to `main`. Publishing waits for the container,
deployment, identity, and Kubernetes checks. The release is a reproducible lab
with simulated SaaS provisioning and does not certify a production environment.

## Documentation

- [Authentication and authorization](docs/authentication.md)
- [Architecture](docs/architecture.md)
- [RBAC policy](docs/rbac-policy.md)
- [Security decisions](docs/security.md)
- [Operations runbook](docs/runbook.md)
- [GitHub integration](docs/github-integration.md)

## Safety boundary

All employees are fictional and all access-changing SaaS operations are local
simulations. The GitHub integration performs read-only directory requests and
does not change accounts or permissions. The repository contains no production
credentials.
