from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth_models import (
    AccessPermission,
    AuthenticatedPrincipal,
)
from app.auth_tokens import AccessTokenError, decode_access_token
from app.config import Settings, get_settings

bearer_scheme = HTTPBearer(auto_error=False)


def authentication_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid bearer access token is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_principal(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedPrincipal:
    if credentials is None:
        raise authentication_error()

    try:
        return decode_access_token(
            credentials.credentials,
            settings=settings,
        )
    except AccessTokenError as error:
        raise authentication_error() from error


def require_permission(
    permission: AccessPermission,
) -> Callable[..., AuthenticatedPrincipal]:
    def verify_permission(
        principal: Annotated[
            AuthenticatedPrincipal,
            Depends(get_current_principal),
        ],
    ) -> AuthenticatedPrincipal:
        if permission not in principal.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission.value}' is required",
            )

        return principal

    return verify_permission
