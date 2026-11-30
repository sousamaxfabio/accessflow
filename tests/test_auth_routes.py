from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth_models import AccessPermission, AccessRole
from app.auth_routes import router
from app.auth_tokens import decode_access_token
from app.config import Settings, get_settings


@pytest.fixture
def auth_client() -> Generator[tuple[TestClient, Settings]]:
    settings = Settings(
        _env_file=None,
        approval_api_key="test-reviewer-secret",
        auditor_api_key="test-auditor-secret",
        jwt_signing_key="test-signing-key-that-is-long-enough",
    )

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(test_app) as client:
        yield client, settings


def test_reviewer_client_receives_short_lived_token(
    auth_client: tuple[TestClient, Settings],
):
    client, settings = auth_client

    response = client.post(
        "/auth/token",
        data={
            "grant_type": "client_credentials",
            "client_id": "accessflow-reviewer",
            "client_secret": "test-reviewer-secret",
        },
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"

    body = response.json()
    principal = decode_access_token(
        body["access_token"],
        settings=settings,
    )

    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert principal.role == AccessRole.REVIEWER
    assert AccessPermission.DECIDE_APPROVAL in principal.permissions


def test_auditor_token_does_not_receive_approval_permission(
    auth_client: tuple[TestClient, Settings],
):
    client, settings = auth_client

    response = client.post(
        "/auth/token",
        data={
            "grant_type": "client_credentials",
            "client_id": "accessflow-auditor",
            "client_secret": "test-auditor-secret",
        },
    )

    principal = decode_access_token(
        response.json()["access_token"],
        settings=settings,
    )

    assert response.status_code == 200
    assert principal.role == AccessRole.AUDITOR
    assert AccessPermission.READ_AUDIT in principal.permissions
    assert AccessPermission.DECIDE_APPROVAL not in principal.permissions


def test_invalid_client_secret_is_rejected(
    auth_client: tuple[TestClient, Settings],
):
    client, _ = auth_client

    response = client.post(
        "/auth/token",
        data={
            "grant_type": "client_credentials",
            "client_id": "accessflow-reviewer",
            "client_secret": "wrong-secret",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid client credentials"


def test_unsupported_grant_type_is_rejected(
    auth_client: tuple[TestClient, Settings],
):
    client, _ = auth_client

    response = client.post(
        "/auth/token",
        data={
            "grant_type": "password",
            "client_id": "accessflow-reviewer",
            "client_secret": "test-reviewer-secret",
        },
    )

    assert response.status_code == 400
    assert "client_credentials" in response.json()["detail"]
