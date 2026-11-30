"""Run the AccessFlow approval demo against a local instance."""

import argparse
from uuid import uuid4

import httpx

from app.config import Settings


class DemoError(Exception):
    """The demo did not observe the expected API behavior."""


def check_status(label: str, response: httpx.Response, expected: int) -> None:
    print(f"{label:<35} {response.status_code}")
    if response.status_code != expected:
        raise DemoError(f"{label}: expected HTTP {expected}.")


def bearer_header(client: httpx.Client, client_id: str, secret: str) -> dict[str, str]:
    response = client.post(
        "/auth/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
        },
    )
    check_status(f"Get token for {client_id}", response, 200)
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def run_demo(client: httpx.Client, settings: Settings) -> None:
    reviewer = bearer_header(client, "accessflow-reviewer", settings.approval_api_key)
    auditor = bearer_header(
        client, "accessflow-auditor", settings.auditor_api_key.get_secret_value()
    )

    response = client.post(
        "/access-requests",
        json={
            "event_id": f"demo-{uuid4()}",
            "employee_id": "EMP-DEMO",
            "employee_name": "Demo Employee",
            "department": "engineering",
            "action": "onboard",
            "target_role": "automation_engineer",
            "requested_by": "demo@example.test",
            "reason": "Fictional Stage 1 approval demonstration",
        },
    )
    check_status("Submit fictional request", response, 202)
    request = response.json()
    if request["status"] != "pending_approval":
        raise DemoError("The request did not enter pending approval.")

    request_path = f"/access-requests/{request['request_id']}"
    decision_path = f"{request_path}/decision"
    decision = {"decision": "approve", "comments": "Approved in the local demo."}

    check_status("Approve anonymously", client.post(decision_path, json=decision), 401)
    check_status(
        "Approve as auditor",
        client.post(decision_path, headers=auditor, json=decision),
        403,
    )
    response = client.post(decision_path, headers=reviewer, json=decision)
    check_status("Approve as reviewer", response, 200)
    result = response.json()
    if (
        result["status"] != "completed"
        or result["approval_decision"] != "approve"
        or result["approval_reviewer"] != "accessflow-reviewer"
    ):
        raise DemoError("The final status or recorded decision did not match.")

    response = client.get(f"{request_path}/audit", headers=auditor)
    check_status("Read audit history as auditor", response, 200)
    events = [entry["event_type"] for entry in response.json()]
    if "approval_decided" not in events:
        raise DemoError("The audit history did not contain the decision event.")
    print("Audit trail:", " -> ".join(events))

    check_status(
        "Repeat approval as reviewer",
        client.post(decision_path, headers=reviewer, json=decision),
        409,
    )
    print(f"Demo passed. Request ID: {request['request_id']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="Local API port")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{args.port}", timeout=10, trust_env=False
        ) as client:
            run_demo(client, Settings())
    except DemoError as error:
        print(f"Demo failed: {error}")
        return 1
    except httpx.RequestError:
        print("Demo failed: could not reach the local API. Check the server and port.")
        return 1
    except (KeyError, TypeError, ValueError):
        print("Demo failed: unexpected response or invalid local configuration.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
