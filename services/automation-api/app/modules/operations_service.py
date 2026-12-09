"""Integration probes, persisted alert reconciliation and operations queries."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.billing_models import UsageCounter
from app.modules.connector_runtime import resolve_connector
from app.modules.connectors.base import ConnectorError
from app.modules.integration_models import (
    InboundWebhookEvent,
    IntegrationConnection,
    WebhookDelivery,
)
from app.modules.m8_models import WorkflowRun
from app.modules.m9_models import IntegrationHealthCheck, OperationsAlert

_SAFE_ERROR = re.compile(r"^[a-zA-Z0-9_.-]{1,80}$")


def safe_connector_error_code(error: Exception) -> str:
    """Return a stable code, never an upstream body, URL, token or exception message."""

    candidate = error.code if isinstance(error, ConnectorError) else "connector_unavailable"
    return candidate if _SAFE_ERROR.fullmatch(candidate) else "connector_unavailable"


def usage_alert_severity(quantity: int, limit: int, warning_percent: int = 80) -> str | None:
    """Return an alert level only when a real persisted quota snapshot exists."""

    if limit <= 0 or quantity < 0:
        return None
    percentage = (quantity / limit) * 100
    if percentage >= 100:
        return "critical"
    if percentage >= warning_percent:
        return "warning"
    return None


async def check_integration_health(
    session: AsyncSession,
    connection: IntegrationConnection,
) -> IntegrationHealthCheck:
    """Run one bounded connector health probe and persist its result."""

    started = time.perf_counter()
    checked_at = datetime.now(UTC)
    status = "healthy"
    error_code: str | None = None
    connector: Any = None

    if connection.status == "disabled":
        raise ValueError("A disabled integration cannot be health-checked.")

    try:
        # The timeout is an overall probe budget, not a fresh allowance for
        # connector construction plus another allowance for the HTTP request.
        async with asyncio.timeout(settings.integration_health_check_timeout_seconds):
            _resolved, connector = await resolve_connector(
                session,
                organization_id=connection.organization_id,
                integration_id=connection.id,
                allow_unverified=True,
            )
            result = await connector.health_check()
            if not isinstance(result, dict) or result.get("status") != "connected":
                raise ConnectorError(
                    "invalid_health_response", "Connector health check failed."
                )
    except TimeoutError:
        status = "unhealthy"
        error_code = "health_check_timeout"
    except Exception as exc:
        status = "unhealthy"
        error_code = safe_connector_error_code(exc)
    finally:
        if connector is not None:
            try:
                await asyncio.wait_for(connector.aclose(), timeout=2.0)
            except Exception:
                pass

    duration_ms = max(0, round((time.perf_counter() - started) * 1000))
    connection.last_checked_at = checked_at
    if status == "healthy":
        connection.status = "connected"
        connection.last_connected_at = checked_at
        connection.last_error_code = None
    else:
        connection.status = "error"
        connection.last_error_code = error_code

    row = IntegrationHealthCheck(
        organization_id=connection.organization_id,
        integration_id=connection.id,
        status=status,
        duration_ms=duration_ms,
        error_code=error_code,
        checked_at=checked_at,
    )
    session.add(row)
    await session.flush()
    return row


async def upsert_operations_alert(
    session: AsyncSession,
    *,
    organization_id: UUID,
    fingerprint: str,
    category: str,
    severity: str,
    title: str,
    message: str,
    source_type: str,
    source_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> OperationsAlert:
    """Update an open alert or re-open a resolved alert without creating duplicates."""

    now = datetime.now(UTC)
    statement = (
        select(OperationsAlert)
        .where(
            OperationsAlert.organization_id == organization_id,
            OperationsAlert.fingerprint == fingerprint,
        )
        .with_for_update()
    )
    row = await session.scalar(statement)
    if row is None:
        try:
            # The unique fingerprint is the final deduplication guard when a
            # manual check and the monitor worker reconcile at the same time.
            async with session.begin_nested():
                row = OperationsAlert(
                    organization_id=organization_id,
                    fingerprint=fingerprint,
                    category=category,
                    severity=severity,
                    title=title[:180],
                    message=message,
                    status="open",
                    source_type=source_type,
                    source_id=source_id,
                    occurrence_count=1,
                    first_seen_at=now,
                    last_seen_at=now,
                    metadata_json=metadata or {},
                )
                session.add(row)
                await session.flush()
            return row
        except IntegrityError:
            row = await session.scalar(statement)
            if row is None:
                raise

    row.severity = severity
    row.title = title[:180]
    row.message = message
    row.source_type = source_type
    row.source_id = source_id
    row.occurrence_count += 1
    row.last_seen_at = now
    row.metadata_json = metadata or {}
    if row.status == "resolved":
        row.status = "open"
        row.acknowledged_at = None
        row.acknowledged_by_user_id = None
    row.resolved_at = None
    await session.flush()
    return row


async def resolve_operations_alert(
    session: AsyncSession,
    *,
    organization_id: UUID,
    fingerprint: str,
) -> bool:
    row = await session.scalar(
        select(OperationsAlert)
        .where(
            OperationsAlert.organization_id == organization_id,
            OperationsAlert.fingerprint == fingerprint,
            OperationsAlert.status != "resolved",
        )
        .with_for_update()
    )
    if row is None:
        return False
    row.status = "resolved"
    row.resolved_at = datetime.now(UTC)
    row.updated_at = datetime.now(UTC)
    return True


async def reconcile_operations_alerts(
    session: AsyncSession,
    organization_id: UUID,
) -> dict[str, int]:
    """Create or resolve alerts from persisted connector, queue and usage records."""

    now = datetime.now(UTC)
    created_or_updated = 0
    resolved = 0
    threshold = settings.operations_alert_failure_threshold

    integrations = await session.scalars(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == organization_id,
        )
    )
    for integration in integrations.all():
        fingerprint = f"integration-unhealthy:{integration.id}"
        if integration.status == "disabled":
            resolved += await resolve_operations_alert(
                session, organization_id=organization_id, fingerprint=fingerprint
            )
            continue
        checks = await session.scalars(
            select(IntegrationHealthCheck)
            .where(
                IntegrationHealthCheck.organization_id == organization_id,
                IntegrationHealthCheck.integration_id == integration.id,
            )
            .order_by(IntegrationHealthCheck.checked_at.desc())
            .limit(threshold)
        )
        recent = list(checks.all())
        if len(recent) >= threshold and all(item.status == "unhealthy" for item in recent):
            await upsert_operations_alert(
                session,
                organization_id=organization_id,
                fingerprint=fingerprint,
                category="integration",
                severity="critical",
                title=f"Integration unavailable: {integration.name}",
                message=(
                    f"The {integration.provider} connection failed {threshold} consecutive "
                    "health checks. Review its credentials, endpoint configuration and "
                "upstream availability."
                ),
                source_type="integration",
                source_id=str(integration.id),
                metadata={
                    "consecutive_failures": threshold,
                    "error_code": integration.last_error_code,
                },
            )
            created_or_updated += 1
        else:
            resolved += await resolve_operations_alert(
                session, organization_id=organization_id, fingerprint=fingerprint
            )

    async def count(model: Any, *conditions: Any) -> int:
        return int(
            await session.scalar(
                select(func.count(model.id)).where(
                    model.organization_id == organization_id, *conditions
                )
            )
            or 0
        )

    dead_letter_count = await count(WebhookDelivery, WebhookDelivery.status == "dead_letter")
    dead_letter_key = "webhook-dead-letter"
    if dead_letter_count:
        await upsert_operations_alert(
            session,
            organization_id=organization_id,
            fingerprint=dead_letter_key,
            category="webhook",
            severity="warning",
            title="Outbound webhook deliveries need attention",
            message=(
                f"{dead_letter_count} outbound delivery record(s) are in the "
                "dead-letter state."
            ),
            source_type="webhook_delivery",
            metadata={"dead_letter_count": dead_letter_count},
        )
        created_or_updated += 1
    else:
        resolved += await resolve_operations_alert(
            session, organization_id=organization_id, fingerprint=dead_letter_key
        )

    inbound_failed = await count(InboundWebhookEvent, InboundWebhookEvent.status == "failed")
    inbound_key = "inbound-webhook-failures"
    if inbound_failed:
        await upsert_operations_alert(
            session,
            organization_id=organization_id,
            fingerprint=inbound_key,
            category="webhook",
            severity="warning",
            title="Inbound webhook events failed",
            message=f"{inbound_failed} inbound event(s) remain in the failed state.",
            source_type="inbound_webhook_event",
            metadata={"failed_event_count": inbound_failed},
        )
        created_or_updated += 1
    else:
        resolved += await resolve_operations_alert(
            session, organization_id=organization_id, fingerprint=inbound_key
        )

    dead_workflows = await count(WorkflowRun, WorkflowRun.status == "dead_letter")
    workflow_key = "workflow-dead-letter"
    if dead_workflows:
        await upsert_operations_alert(
            session,
            organization_id=organization_id,
            fingerprint=workflow_key,
            category="workflow",
            severity="warning",
            title="Workflow runs require operator review",
            message=f"{dead_workflows} workflow run(s) are in the dead-letter state.",
            source_type="workflow_run",
            metadata={"dead_letter_count": dead_workflows},
        )
        created_or_updated += 1
    else:
        resolved += await resolve_operations_alert(
            session, organization_id=organization_id, fingerprint=workflow_key
        )

    usage_rows = await session.scalars(
        select(UsageCounter).where(
            UsageCounter.organization_id == organization_id,
            UsageCounter.period_end > now,
            UsageCounter.limit_snapshot.is_not(None),
        )
    )
    warning_percent = settings.operations_usage_warning_percent
    active_usage_fingerprints: set[str] = set()
    for usage in usage_rows.all():
        quota = int(usage.limit_snapshot or 0)
        fingerprint = f"usage-quota:{usage.entitlement_key}:{usage.period_start.isoformat()}"
        active_usage_fingerprints.add(fingerprint)
        severity = usage_alert_severity(usage.quantity, quota, warning_percent)
        if severity is None:
            resolved += await resolve_operations_alert(
                session, organization_id=organization_id, fingerprint=fingerprint
            )
            continue
        percentage = min(999, round((usage.quantity / quota) * 100)) if quota else 0
        await upsert_operations_alert(
            session,
            organization_id=organization_id,
            fingerprint=fingerprint,
            category="usage_budget",
            severity=severity,
            title=f"Usage budget {percentage}% consumed: {usage.entitlement_key}",
            message=(
                f"{usage.quantity} of {quota} units have been recorded in the current "
                f"billing period ({percentage}%)."
            ),
            source_type="usage_counter",
            source_id=str(usage.id),
            metadata={
                "entitlement_key": usage.entitlement_key,
                "quantity": int(usage.quantity),
                "limit": quota,
                "period_start": usage.period_start.isoformat(),
                "period_end": usage.period_end.isoformat(),
                "warning_percent": warning_percent,
            },
        )
        created_or_updated += 1

    # A counter drops out of the current-period query when its billing period
    # ends. Resolve its previous warning instead of leaving a stale alert open.
    stale_usage_alerts = await session.scalars(
        select(OperationsAlert).where(
            OperationsAlert.organization_id == organization_id,
            OperationsAlert.category == "usage_budget",
            OperationsAlert.status != "resolved",
        )
    )
    for alert in stale_usage_alerts.all():
        if alert.fingerprint not in active_usage_fingerprints:
            resolved += await resolve_operations_alert(
                session,
                organization_id=organization_id,
                fingerprint=alert.fingerprint,
            )

    return {"created_or_updated": created_or_updated, "resolved": resolved}


async def list_operations_alerts(
    session: AsyncSession,
    *,
    organization_id: UUID,
    status_filter: str | None = None,
    limit: int = 100,
) -> list[OperationsAlert]:
    statement = select(OperationsAlert).where(
        OperationsAlert.organization_id == organization_id
    )
    if status_filter is not None:
        statement = statement.where(OperationsAlert.status == status_filter)
    result = await session.scalars(
        statement.order_by(
            OperationsAlert.last_seen_at.desc(), OperationsAlert.id.desc()
        ).limit(limit)
    )
    return list(result.all())


async def integration_health_summary(
    session: AsyncSession,
    *,
    organization_id: UUID,
) -> dict[str, int]:
    healthy = int(
        await session.scalar(
            select(func.count(IntegrationHealthCheck.id)).where(
                IntegrationHealthCheck.organization_id == organization_id,
                IntegrationHealthCheck.status == "healthy",
                IntegrationHealthCheck.checked_at >= datetime.now(UTC) - timedelta(days=1),
            )
        )
        or 0
    )
    unhealthy = int(
        await session.scalar(
            select(func.count(IntegrationHealthCheck.id)).where(
                IntegrationHealthCheck.organization_id == organization_id,
                IntegrationHealthCheck.status == "unhealthy",
                IntegrationHealthCheck.checked_at >= datetime.now(UTC) - timedelta(days=1),
            )
        )
        or 0
    )
    return {"healthy_checks_24h": healthy, "unhealthy_checks_24h": unhealthy}
