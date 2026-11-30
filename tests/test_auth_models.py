import pytest
from pydantic import ValidationError

from app.auth_models import (
    ROLE_PERMISSIONS,
    AccessPermission,
    AccessRole,
    TokenClaims,
)


def test_reviewer_has_approval_permissions():
    permissions = ROLE_PERMISSIONS[AccessRole.REVIEWER]

    assert AccessPermission.READ_PENDING in permissions
    assert AccessPermission.DECIDE_APPROVAL in permissions
    assert AccessPermission.READ_AUDIT in permissions


def test_auditor_can_read_audit_but_cannot_approve():
    permissions = ROLE_PERMISSIONS[AccessRole.AUDITOR]

    assert permissions == frozenset({AccessPermission.READ_AUDIT})
    assert AccessPermission.DECIDE_APPROVAL not in permissions


def test_token_claims_reject_unexpected_data():
    with pytest.raises(ValidationError):
        TokenClaims.model_validate(
            {
                "sub": "reviewer-service",
                "role": "reviewer",
                "scope": "approval:write",
                "iss": "accessflow",
                "aud": "accessflow-api",
                "iat": 1,
                "exp": 2,
                "jti": "token-001",
                "administrator": True,
            }
        )
