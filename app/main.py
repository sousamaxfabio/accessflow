from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth_dependencies import require_permission
from app.auth_models import (
    AccessPermission,
    AuthenticatedPrincipal,
)
from app.auth_routes import router as auth_router
from app.config import get_settings
from app.database import get_db, init_database
from app.github_dependencies import github_client_context
from app.github_routes import router as github_router
from app.logging_config import configure_logging
from app.policies import RolePolicy
from app.policy_engine import get_role_policy
from app.request_logging import RequestLoggingMiddleware
from app.responses import (
    AccessRequestAccepted,
    AccessRequestDetail,
    AuditEventView,
)
from app.schemas import (
    AccessRequestCreate,
    ApprovalDecisionCreate,
    ApprovalDecisionSubmit,
    EmployeeRole,
)
from app.services import (
    InvalidStateTransitionError,
    RequestNotFoundError,
    decide_access_request,
    get_access_request,
    list_audit_events,
    list_pending_requests,
    to_accepted,
    to_audit_view,
    to_detail,
)
from app.services import (
    create_access_request as create_access_request_service,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_database()

    async with github_client_context(get_settings()) as github_client:
        app.state.github_client = github_client
        yield


logger = configure_logging(get_settings().log_level)


app = FastAPI(
    title="AccessFlow API",
    version="1.2.0",
    description=(
        "Human-approved, policy-driven SaaS access orchestration with "
        "idempotency, JWT authorization and audit history."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    RequestLoggingMiddleware,
    logger=logger,
)
app.include_router(auth_router)
app.include_router(github_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/ready", responses={503: {"description": "Database unavailable"}})
def readiness(session: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from error
    return {"status": "ready"}


@app.post(
    "/access-requests",
    response_model=AccessRequestAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_access_request(
    request: AccessRequestCreate,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> AccessRequestAccepted:
    record, duplicate = create_access_request_service(session, request)
    if duplicate:
        response.status_code = status.HTTP_200_OK
    return to_accepted(record, duplicate)


@app.get(
    "/access-requests/pending",
    response_model=list[AccessRequestDetail],
)
def read_pending_requests(
    _principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permission(AccessPermission.READ_PENDING)),
    ],
    session: Annotated[Session, Depends(get_db)],
) -> list[AccessRequestDetail]:
    return [to_detail(record) for record in list_pending_requests(session)]


@app.get(
    "/access-requests/{request_id}",
    response_model=AccessRequestDetail,
)
def read_access_request(
    request_id: UUID,
    session: Annotated[Session, Depends(get_db)],
) -> AccessRequestDetail:
    try:
        return to_detail(get_access_request(session, request_id))
    except RequestNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@app.post(
    "/access-requests/{request_id}/decision",
    response_model=AccessRequestDetail,
)
def submit_approval_decision(
    request_id: UUID,
    decision: ApprovalDecisionSubmit,
    principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permission(AccessPermission.DECIDE_APPROVAL)),
    ],
    session: Annotated[Session, Depends(get_db)],
) -> AccessRequestDetail:
    trusted_decision = ApprovalDecisionCreate(
        decision=decision.decision,
        reviewer=principal.subject,
        comments=decision.comments,
    )

    try:
        return to_detail(
            decide_access_request(
                session,
                request_id,
                trusted_decision,
            )
        )
    except RequestNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except InvalidStateTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@app.get(
    "/access-requests/{request_id}/audit",
    response_model=list[AuditEventView],
)
def read_audit_history(
    request_id: UUID,
    _principal: Annotated[
        AuthenticatedPrincipal,
        Depends(require_permission(AccessPermission.READ_AUDIT)),
    ],
    session: Annotated[Session, Depends(get_db)],
) -> list[AuditEventView]:
    try:
        return [
            to_audit_view(event) for event in list_audit_events(session, request_id)
        ]
    except RequestNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@app.get(
    "/policies/{role}",
    response_model=RolePolicy,
)
def read_role_policy(role: EmployeeRole) -> RolePolicy:
    return get_role_policy(role)
