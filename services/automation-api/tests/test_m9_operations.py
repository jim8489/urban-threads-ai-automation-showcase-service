from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.connectors.base import ConnectorError
from app.modules.integration_models import IntegrationConnection
from app.modules.m9_models import IntegrationHealthCheck
from app.modules.models import Organization
from app.modules.operations_service import (
    list_operations_alerts,
    safe_connector_error_code,
    upsert_operations_alert,
    usage_alert_severity,
)


def test_connector_error_code_never_exposes_message_or_arbitrary_text() -> None:
    safe = ConnectorError("upstream_timeout", "https://private.example/token=secret")
    assert safe_connector_error_code(safe) == "upstream_timeout"
    assert safe_connector_error_code(RuntimeError("secret token=abc")) == "connector_unavailable"
    assert safe_connector_error_code(ConnectorError("bad code with spaces", "sensitive")) == (
        "connector_unavailable"
    )


def test_usage_alert_severity_uses_only_positive_persisted_quotas() -> None:
    assert usage_alert_severity(79, 100) is None
    assert usage_alert_severity(80, 100) == "warning"
    assert usage_alert_severity(100, 100) == "critical"
    assert usage_alert_severity(500, 0) is None


@pytest.mark.asyncio
async def test_alert_fingerprint_is_deduplicated_and_tenant_scoped(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        first_org = Organization(name="Ops A", slug=f"ops-a-{uuid4().hex[:8]}")
        second_org = Organization(name="Ops B", slug=f"ops-b-{uuid4().hex[:8]}")
        session.add_all([first_org, second_org])
        await session.flush()
        alert = await upsert_operations_alert(
            session,
            organization_id=first_org.id,
            fingerprint="webhook-dead-letter",
            category="webhook",
            severity="warning",
            title="Dead letter",
            message="One delivery needs review.",
            source_type="webhook_delivery",
        )
        alert_id = alert.id
        await session.commit()

        updated = await upsert_operations_alert(
            session,
            organization_id=first_org.id,
            fingerprint="webhook-dead-letter",
            category="webhook",
            severity="critical",
            title="Dead letter updated",
            message="Two deliveries need review.",
            source_type="webhook_delivery",
            metadata={"count": 2},
        )
        await session.commit()
        assert updated.id == alert_id
        assert updated.occurrence_count == 2
        assert updated.severity == "critical"

        first_rows = await list_operations_alerts(
            session, organization_id=first_org.id
        )
        second_rows = await list_operations_alerts(
            session, organization_id=second_org.id
        )
        assert len(first_rows) == 1
        assert second_rows == []


@pytest.mark.asyncio
async def test_monitoring_records_are_tenant_scoped(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization = Organization(name="Health checks", slug=f"health-{uuid4().hex[:8]}")
        session.add(organization)
        await session.flush()
        connection = IntegrationConnection(
            organization_id=organization.id,
            provider="urban_threads",
            name="Demo connection",
            base_url="http://127.0.0.1:8001",
            status="connected",
            config_json={},
        )
        session.add(connection)
        await session.flush()
        check = IntegrationHealthCheck(
            organization_id=organization.id,
            integration_id=connection.id,
            status="healthy",
            duration_ms=12,
            error_code=None,
            checked_at=datetime.now(UTC),
        )
        session.add(check)
        await session.commit()
        rows = await session.scalars(
            select(IntegrationHealthCheck).where(
                IntegrationHealthCheck.organization_id == organization.id,
                IntegrationHealthCheck.integration_id == connection.id,
            )
        )
        result = list(rows.all())
        assert len(result) == 1
        assert result[0].status == "healthy"
        assert result[0].duration_ms == 12


@pytest.mark.asyncio
async def test_expired_usage_budget_alert_is_resolved(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.m9_models import OperationsAlert
    from app.modules.operations_service import reconcile_operations_alerts

    async with test_session_factory() as session:
        organization = Organization(
            name="Expired quota", slug=f"expired-quota-{uuid4().hex[:8]}"
        )
        session.add(organization)
        await session.flush()
        alert = OperationsAlert(
            organization_id=organization.id,
            fingerprint="usage-quota:messages:2020-01-01T00:00:00+00:00",
            category="usage_budget",
            severity="warning",
            title="Expired usage warning",
            message="The previous billing period reached its warning threshold.",
            status="open",
            source_type="usage_counter",
            occurrence_count=1,
            metadata_json={},
        )
        session.add(alert)
        await session.flush()

        result = await reconcile_operations_alerts(session, organization.id)
        await session.commit()
        await session.refresh(alert)

        assert result["resolved"] == 1
        assert alert.status == "resolved"
