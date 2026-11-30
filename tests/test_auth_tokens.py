from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.auth_models import (
    AccessPermission,
    AccessRole,
)
from app.auth_tokens import (
    AccessTokenError,
    create_access_token,
    decode_access_token,
)
from app.config import Settings


def build_settings(
    signing_key: str = "test-signing-key-that-is-long-enough",
) -> Settings:
    return Settings(
        _env_file=None,
        jwt_signing_key=signing_key,
        jwt_access_token_minutes=15,
    )


def test_access_token_round_trip_returns_trusted_principal():
    settings = build_settings()

    response = create_access_token(
        subject="reviewer-service",
        role=AccessRole.REVIEWER,
        settings=settings,
    )
    principal = decode_access_token(
        response.access_token,
        settings=settings,
    )

    assert response.token_type == "bearer"
    assert response.expires_in == 900
    assert principal.subject == "reviewer-service"
    assert principal.role == AccessRole.REVIEWER
    assert AccessPermission.DECIDE_APPROVAL in principal.permissions


def test_token_signed_with_another_key_is_rejected():
    token = create_access_token(
        subject="reviewer-service",
        role=AccessRole.REVIEWER,
        settings=build_settings("first-signing-key-that-is-long-enough"),
    )

    with pytest.raises(
        AccessTokenError,
        match="Access token is invalid or expired",
    ):
        decode_access_token(
            token.access_token,
            settings=build_settings("second-signing-key-that-is-long-enough"),
        )


def test_expired_token_is_rejected():
    token = create_access_token(
        subject="reviewer-service",
        role=AccessRole.REVIEWER,
        settings=build_settings(),
        now=datetime(2020, 1, 1, tzinfo=UTC),
    )

    with pytest.raises(
        AccessTokenError,
        match="Access token is invalid or expired",
    ):
        decode_access_token(
            token.access_token,
            settings=build_settings(),
        )


def test_token_with_permissions_that_do_not_match_role_is_rejected():
    settings = build_settings()
    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=15)

    token = jwt.encode(
        {
            "sub": "reviewer-service",
            "role": "reviewer",
            "scope": "audit:read",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
            "jti": "mismatched-scope-token",
        },
        settings.jwt_signing_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(
        AccessTokenError,
        match="permissions do not match its role",
    ):
        decode_access_token(token, settings=settings)
