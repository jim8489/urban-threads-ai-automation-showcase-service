"""Tenant-scoped integration history, alert lifecycle and operations endpoints."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select

from app.api.dependencies import CsrfProtectedIdentity, CurrentIdentity, DatabaseSession
from app.core.config import settings
from app.modules.audit_service import record_audit_event
from app.modules.identity_models import OrganizationMembership
from app.modules.integration_models import (
    InboundWebhookEvent,
    IntegrationConnection,
    WebhookDelivery,
)
from app.modules.m8_models import WorkflowRun
from app.modules.m9_models import IntegrationHealthCheck, OperationsAlert
from app.modules.m9_schemas import IntegrationHealthCheckRead, OperationsAlertRead
from app.modules.membership_service import can_administer, can_read, get_active_membership
from app.modules.observability import request_id_context
from app.modules.operations_service import (
    check_integration_health,
    integration_health_summary,
    list_operations_alerts,
    reconcile_operations_alerts,
)

router = APIRouter(prefix="/api/v1", tags=["operations and monitoring"])


async def _membership(
    session: DatabaseSession,
    identity: CurrentIdentity,
    organization_id: UUID,
    *,
    admin: bool = False,
) -> OrganizationMembership:
    membership = await get_active_membership(session, identity.user.id, organization_id)
    if membership is None or not can_read(membership.role):
        raise HTTPException(status_code=404, detail="Organization not found")
    if admin and not can_administer(membership.role):
        raise HTTPException(
            status_code=403,
            detail="Organization administrator privileges are required",
        )
    return membership


def _check_read(row: IntegrationHealthCheck) -> IntegrationHealthCheckRead:
    return IntegrationHealthCheckRead.model_validate(row)


def _alert_read(row: OperationsAlert) -> OperationsAlertRead:
    return OperationsAlertRead.model_validate(row)


@router.get(
    "/organizations/{organization_id}/operations/overview",
    summary="Tenant operations health and alert counts",
)
async def get_operations_overview(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> dict[str, object]:
    await _membership(session, identity, organization_id)
    async def count(model: Any, *conditions: Any) -> int:
        return int(
            await session.scalar(
                select(func.count(model.id)).where(
                    model.organization_id == organization_id, *conditions
                )
            )
            or 0
        )

    open_alerts = await count(OperationsAlert, OperationsAlert.status == "open")
    acknowledged_alerts = await count(
        OperationsAlert, OperationsAlert.status == "acknowledged"
    )
    critical_alerts = await count(
        OperationsAlert,
        OperationsAlert.severity == "critical",
        OperationsAlert.status != "resolved",
    )
    configured = await count(IntegrationConnection)
    connected = await count(
        IntegrationConnection, IntegrationConnection.status == "connected"
    )
    pending_webhooks = await count(
        WebhookDelivery,
        WebhookDelivery.status.in_(("pending", "processing")),
    )
    failed_inbound_events = await count(
        InboundWebhookEvent, InboundWebhookEvent.status == "failed"
    )
    queued_workflows = await count(
        WorkflowRun, WorkflowRun.status.in_(("queued", "running"))
    )
    health = await integration_health_summary(session, organization_id=organization_id)
    counts = {
        "open_alerts": open_alerts,
        "acknowledged_alerts": acknowledged_alerts,
        "critical_alerts": critical_alerts,
        "integrations_configured": configured,
        "integrations_connected": connected,
        "pending_webhook_deliveries": pending_webhooks,
        "failed_inbound_events": failed_inbound_events,
        "queued_workflow_runs": queued_workflows,
    }
    return {
        **counts,
        **health,
        "generated_at": datetime.now(UTC),
    }


@router.get(
    "/organizations/{organization_id}/operations/alerts",
    response_model=list[OperationsAlertRead],
)
async def get_operations_alerts(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    status_filter: str | None = Query(
        default=None,
        alias="status",
        pattern="^(open|acknowledged|resolved)$",
    ),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[OperationsAlertRead]:
    await _membership(session, identity, organization_id)
    rows = await list_operations_alerts(
        session,
        organization_id=organization_id,
        status_filter=status_filter,
        limit=limit,
    )
    return [_alert_read(row) for row in rows]


@router.post(
    "/organizations/{organization_id}/operations/alerts/{alert_id}/acknowledge",
    response_model=OperationsAlertRead,
)
async def acknowledge_operations_alert(
    organization_id: UUID,
    alert_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> OperationsAlertRead:
    membership = await get_active_membership(session, identity.user.id, organization_id)
    if membership is None or not can_administer(membership.role):
        raise HTTPException(
            status_code=403,
            detail="Organization administrator privileges are required",
        )
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")
    row = await session.scalar(
        select(OperationsAlert)
        .where(
            OperationsAlert.id == alert_id,
            OperationsAlert.organization_id == organization_id,
        )
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Operations alert not found")
    if row.status == "resolved":
        raise HTTPException(status_code=409, detail="A resolved alert cannot be acknowledged")
    row.status = "acknowledged"
    row.acknowledged_at = datetime.now(UTC)
    row.acknowledged_by_user_id = identity.user.id
    record_audit_event(
        session,
        action="operations.alert.acknowledged",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="operations_alert",
        resource_id=str(row.id),
        request_id=request_id_context.get(),
        details={"fingerprint": row.fingerprint, "severity": row.severity},
    )
    await session.commit()
    await session.refresh(row)
    return _alert_read(row)


@router.post(
    "/organizations/{organization_id}/operations/alerts/{alert_id}/resolve",
    response_model=OperationsAlertRead,
)
async def resolve_operations_alert_api(
    organization_id: UUID,
    alert_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> OperationsAlertRead:
    membership = await get_active_membership(session, identity.user.id, organization_id)
    if membership is None or not can_administer(membership.role):
        raise HTTPException(
            status_code=403,
            detail="Organization administrator privileges are required",
        )
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")
    row = await session.scalar(
        select(OperationsAlert)
        .where(
            OperationsAlert.id == alert_id,
            OperationsAlert.organization_id == organization_id,
        )
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Operations alert not found")
    row.status = "resolved"
    row.resolved_at = datetime.now(UTC)
    record_audit_event(
        session,
        action="operations.alert.resolved",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="operations_alert",
        resource_id=str(row.id),
        request_id=request_id_context.get(),
        details={"fingerprint": row.fingerprint},
    )
    await session.commit()
    await session.refresh(row)
    return _alert_read(row)


@router.get(
    "/organizations/{organization_id}/operations/integrations/{integration_id}/health-history",
    response_model=list[IntegrationHealthCheckRead],
)
async def get_integration_health_history(
    organization_id: UUID,
    integration_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[IntegrationHealthCheckRead]:
    await _membership(session, identity, organization_id)
    connection = await session.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.id == integration_id,
            IntegrationConnection.organization_id == organization_id,
        )
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Integration not found")
    rows = await session.scalars(
        select(IntegrationHealthCheck)
        .where(
            IntegrationHealthCheck.integration_id == integration_id,
            IntegrationHealthCheck.organization_id == organization_id,
        )
        .order_by(IntegrationHealthCheck.checked_at.desc())
        .limit(limit)
    )
    return [_check_read(row) for row in rows.all()]


@router.post(
    "/organizations/{organization_id}/operations/integrations/{integration_id}/check",
    response_model=IntegrationHealthCheckRead,
)
async def run_integration_health_check(
    organization_id: UUID,
    integration_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> IntegrationHealthCheckRead:
    membership = await get_active_membership(session, identity.user.id, organization_id)
    if membership is None or not can_administer(membership.role):
        raise HTTPException(
            status_code=403,
            detail="Organization administrator privileges are required",
        )
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")
    connection = await session.scalar(
        select(IntegrationConnection)
        .where(
            IntegrationConnection.id == integration_id,
            IntegrationConnection.organization_id == organization_id,
        )
        .with_for_update()
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Integration not found")
    if connection.status == "disabled":
        raise HTTPException(status_code=409, detail="Enable the integration before testing it")
    result = await check_integration_health(session, connection)
    await reconcile_operations_alerts(session, organization_id)
    record_audit_event(
        session,
        action="integration.health_check.requested",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="integration",
        resource_id=str(integration_id),
        request_id=request_id_context.get(),
        details={
            "status": result.status,
            "duration_ms": result.duration_ms,
            "error_code": result.error_code,
        },
    )
    await session.commit()
    await session.refresh(result)
    return _check_read(result)
