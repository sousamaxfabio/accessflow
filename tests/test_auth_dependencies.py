from collections.abc import Generator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth_dependencies import require_permission
from app.auth_models import (
    AccessPermission,
    AccessRole,
    AuthenticatedPrincipal,
)
from app.auth_tokens import create_access_token
from app.config import Settings, get_settings

protected_app = FastAPI()


@protected_app.get("/protected/approval")
def protected_approval(
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permission(AccessPermission.DECIDE_APPROVAL)),
    ],
) -> dict[str, str]:
    return {
        "subject": principal.subject,
        "role": principal.role.value,
    }


@protected_app.get("/protected/audit")
def protected_audit(
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permission(AccessPermission.READ_AUDIT)),
    ],
) -> dict[str, str]:
    return {
        "subject": principal.subject,
        "role": principal.role.value,
    }


@pytest.fixture
def protected_client() -> Generator[tuple[TestClient, Settings]]:
    settings = Settings(
        _env_file=None,
        jwt_signing_key="test-signing-key-that-is-long-enough",
    )
    protected_app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(protected_app) as client:
        yield client, settings

    protected_app.dependency_overrides.clear()


def authorization_header(
    *,
    role: AccessRole,
    settings: Settings,
) -> dict[str, str]:
    token = create_access_token(
        subject=f"{role.value}-service",
        role=role,
        settings=settings,
    )
    return {
        "Authorization": f"Bearer {token.access_token}",
    }


def test_missing_token_returns_401(
    protected_client: tuple[TestClient, Settings],
):
    client, _ = protected_client

    response = client.get("/protected/approval")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_token_returns_401(
    protected_client: tuple[TestClient, Settings],
):
    client, _ = protected_client

    response = client.get(
        "/protected/approval",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


def test_auditor_is_authenticated_but_cannot_approve(
    protected_client: tuple[TestClient, Settings],
):
    client, settings = protected_client

    response = client.get(
        "/protected/approval",
        headers=authorization_header(
            role=AccessRole.AUDITOR,
            settings=settings,
        ),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == ("Permission 'approval:write' is required")


def test_auditor_can_read_audit_data(
    protected_client: tuple[TestClient, Settings],
):
    client, settings = protected_client

    response = client.get(
        "/protected/audit",
        headers=authorization_header(
            role=AccessRole.AUDITOR,
            settings=settings,
        ),
    )

    assert response.status_code == 200
    assert response.json()["role"] == "auditor"


def test_reviewer_can_approve(
    protected_client: tuple[TestClient, Settings],
):
    client, settings = protected_client

    response = client.get(
        "/protected/approval",
        headers=authorization_header(
            role=AccessRole.REVIEWER,
            settings=settings,
        ),
    )

    assert response.status_code == 200
    assert response.json()["role"] == "reviewer"
