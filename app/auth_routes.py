import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Response, status
from pydantic import SecretStr

from app.auth_models import AccessRole, TokenResponse
from app.auth_tokens import create_access_token
from app.config import Settings, get_settings

router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
)


def authenticate_client(
    *,
    client_id: str,
    client_secret: str,
    settings: Settings,
) -> AccessRole:
    role: AccessRole | None

    if client_id == "accessflow-reviewer":
        expected_secret = settings.approval_api_key
        role = AccessRole.REVIEWER
    elif client_id == "accessflow-auditor":
        expected_secret = settings.auditor_api_key.get_secret_value()
        role = AccessRole.AUDITOR
    else:
        expected_secret = "invalid-client-placeholder"
        role = None

    secret_matches = secrets.compare_digest(
        client_secret,
        expected_secret,
    )

    if role is None or not secret_matches:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid client credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return role


@router.post(
    "/token",
    response_model=TokenResponse,
)
def issue_access_token(
    response: Response,
    grant_type: Annotated[
        str,
        Form(min_length=1, max_length=50),
    ],
    client_id: Annotated[
        str,
        Form(min_length=1, max_length=100),
    ],
    client_secret: Annotated[
        SecretStr,
        Form(),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    if grant_type != "client_credentials":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only the client_credentials grant type is supported",
        )

    role = authenticate_client(
        client_id=client_id,
        client_secret=client_secret.get_secret_value(),
        settings=settings,
    )

    token = create_access_token(
        subject=client_id,
        role=role,
        settings=settings,
    )

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"

    return token
