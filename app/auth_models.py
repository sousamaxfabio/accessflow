from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccessRole(str, Enum):
    REVIEWER = "reviewer"
    AUDITOR = "auditor"


class AccessPermission(str, Enum):
    READ_PENDING = "pending:read"
    DECIDE_APPROVAL = "approval:write"
    READ_AUDIT = "audit:read"


ROLE_PERMISSIONS: dict[AccessRole, frozenset[AccessPermission]] = {
    AccessRole.REVIEWER: frozenset(
        {
            AccessPermission.READ_PENDING,
            AccessPermission.DECIDE_APPROVAL,
            AccessPermission.READ_AUDIT,
        }
    ),
    AccessRole.AUDITOR: frozenset(
        {
            AccessPermission.READ_AUDIT,
        }
    ),
}


class TokenClaims(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(alias="sub", min_length=1, max_length=100)
    role: AccessRole
    scope: str
    issuer: str = Field(alias="iss", min_length=1)
    audience: str = Field(alias="aud", min_length=1)
    issued_at: int = Field(alias="iat", gt=0)
    expires_at: int = Field(alias="exp", gt=0)
    token_id: str = Field(alias="jti", min_length=1)


class AuthenticatedPrincipal(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str
    role: AccessRole
    permissions: frozenset[AccessPermission]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(gt=0)
    scope: str
