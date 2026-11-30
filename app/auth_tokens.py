from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from jwt import InvalidTokenError
from pydantic import ValidationError

from app.auth_models import (
    ROLE_PERMISSIONS,
    AccessRole,
    AuthenticatedPrincipal,
    TokenClaims,
    TokenResponse,
)
from app.config import Settings


class AccessTokenError(Exception):
    """Raised when an access token cannot be trusted."""


def create_access_token(
    *,
    subject: str,
    role: AccessRole,
    settings: Settings,
    now: datetime | None = None,
) -> TokenResponse:
    issued_at = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.jwt_access_token_minutes)
    expires_at = issued_at + lifetime

    permissions = ROLE_PERMISSIONS[role]
    scope = " ".join(sorted(permission.value for permission in permissions))

    payload = {
        "sub": subject,
        "role": role.value,
        "scope": scope,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid4()),
    }

    access_token = jwt.encode(
        payload,
        settings.jwt_signing_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    return TokenResponse(
        access_token=access_token,
        expires_in=int(lifetime.total_seconds()),
        scope=scope,
    )


def decode_access_token(
    token: str,
    *,
    settings: Settings,
) -> AuthenticatedPrincipal:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_signing_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={
                "require": [
                    "sub",
                    "role",
                    "scope",
                    "iss",
                    "aud",
                    "iat",
                    "exp",
                    "jti",
                ]
            },
        )
        claims = TokenClaims.model_validate(payload)
    except (InvalidTokenError, ValidationError) as error:
        raise AccessTokenError("Access token is invalid or expired") from error

    expected_permissions = ROLE_PERMISSIONS[claims.role]
    expected_scope = {permission.value for permission in expected_permissions}
    received_scope = set(claims.scope.split())

    if received_scope != expected_scope:
        raise AccessTokenError("Access token permissions do not match its role")

    return AuthenticatedPrincipal(
        subject=claims.subject,
        role=claims.role,
        permissions=expected_permissions,
    )
