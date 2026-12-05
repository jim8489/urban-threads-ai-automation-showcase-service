
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.dependencies import CurrentIdentity, DatabaseSession
from app.modules.audit_schemas import AuditLogRead
from app.modules.identity_models import AuditLog
from app.modules.membership_service import (
    can_administer,
    get_active_membership,
)


router = APIRouter(
    prefix="/api/v1",
    tags=["audit logs"],
)


@router.get(
    "/organizations/{organization_id}/audit-logs",
    response_model=list[AuditLogRead],
)
async def list_organization_audit_logs(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    before: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[AuditLogRead]:
    """List audit events visible to an organization's administrators."""

    membership = await get_active_membership(
        session,
        identity.user.id,
        organization_id,
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    if not can_administer(membership.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization administrator privileges are required",
        )

    statement = select(AuditLog).where(
        AuditLog.organization_id == organization_id,
    )

    if before is not None:
        statement = statement.where(
            AuditLog.created_at < before,
        )

    statement = (
        statement
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc(),
        )
        .limit(limit)
    )

    result = await session.scalars(statement)

    return [
        AuditLogRead.model_validate(item)
        for item in result.all()
    ]
