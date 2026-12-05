
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_models import AuditLog


def record_audit_event(
    session: AsyncSession,
    *,
    action: str,
    actor_user_id: UUID | None = None,
    organization_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit event to the caller's current database transaction.

    The caller is responsible for committing or rolling back the transaction.
    Passwords, cookies, session tokens and CSRF tokens must never be included.
    """

    event = AuditLog(
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=request_id,
        details=details or {},
    )

    session.add(event)
