import base64
import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.modules.billing_models import PlanEntitlement, PlanPrice, SubscriptionPlan
from app.modules.billing_service import create_trial_subscription
from app.modules.identity_models import User
from app.modules.integration_models import IntegrationConnection
from app.modules.integration_service import IntegrationNotFound, IntegrationQuotaExceeded, create_integration, get_integration, get_integration_credentials
from app.modules.models import Organization


def configure_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.b64encode(b"i" * 32).decode("ascii")
    monkeypatch.setattr(settings, "integration_encryption_keys_raw", json.dumps({"v1": key}))
    monkeypatch.setattr(settings, "integration_active_encryption_key_id", "v1")
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "127.0.0.1,localhost")


async def create_trial_org(session: AsyncSession, slug: str) -> tuple[Organization, User]:
    organization = Organization(name=f"Integration {slug}", slug=f"integration-{slug}")
    user = User(email=f"{slug}@example.test", display_name="Integration Owner",
        password_hash="not-used", is_active=True, email_verified_at=datetime.now(UTC))
    plan = SubscriptionPlan(code=f"plan-{slug}", name=f"Plan {slug}", trial_days=14,
        is_active=True, is_public=True, sort_order=1)
    plan.prices.append(PlanPrice(currency="USD", billing_interval="monthly",
        unit_amount_minor=1000, version=1, is_active=True))
    plan.entitlements.extend([
        PlanEntitlement(entitlement_key="integrations", value_json=1),
        PlanEntitlement(entitlement_key="team_members", value_json=3),
        PlanEntitlement(entitlement_key="monthly_ai_messages", value_json=100),
    ])
    session.add_all([organization, user, plan])
    await session.flush()
    await create_trial_subscription(session, organization_id=organization.id,
        user_id=user.id, plan_code=plan.code, currency="USD", billing_interval="monthly")
    await session.flush()
    return organization, user


@pytest.mark.asyncio
async def test_integration_quota_and_tenant_isolation(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "tenant-one")
        other_org, _ = await create_trial_org(session, "tenant-two")
        connection = await create_integration(session, organization_id=organization.id,
            actor_user_id=user.id, provider="custom_rest", name="Store API",
            base_url="http://127.0.0.1:8001", config={"auth_mode": "none"}, credentials={})
        await session.commit()
        assert connection.organization_id == organization.id
        with pytest.raises(IntegrationQuotaExceeded):
            await create_integration(session, organization_id=organization.id,
                actor_user_id=user.id, provider="custom_rest", name="Second Store",
                base_url="http://127.0.0.1:8001", config={"auth_mode": "none"}, credentials={})
        with pytest.raises(IntegrationNotFound):
            await get_integration(session, organization_id=other_org.id, integration_id=connection.id)


@pytest.mark.asyncio
async def test_integration_credentials_are_encrypted_at_rest(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "encrypted")
        connection = await create_integration(session, organization_id=organization.id,
            actor_user_id=user.id, provider="custom_rest", name="Private API",
            base_url="http://127.0.0.1:8001", config={"auth_mode": "bearer"},
            credentials={"token": "do-not-store-plaintext"})
        await session.commit()
        assert connection.credentials_ciphertext is not None
        assert "do-not-store-plaintext" not in connection.credentials_ciphertext
        assert await get_integration_credentials(connection, organization_id=organization.id) == {
            "token": "do-not-store-plaintext"
        }


@pytest.mark.asyncio
async def test_disabled_integration_stays_disabled_when_credentials_rotate(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.integration_service import disable_integration, rotate_integration_credentials
    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "disabled")
        connection = await create_integration(
            session, organization_id=organization.id, actor_user_id=user.id,
            provider="custom_rest", name="Disabled API",
            base_url="http://127.0.0.1:8001", config={"auth_mode": "bearer"},
            credentials={"token": "old-secret"},
        )
        await disable_integration(
            session, organization_id=organization.id,
            integration_id=connection.id, actor_user_id=user.id,
        )
        updated = await rotate_integration_credentials(
            session, organization_id=organization.id,
            integration_id=connection.id, actor_user_id=user.id,
            credentials={"token": "new-secret"},
        )
        assert updated.status == "disabled"
        assert updated.version == 3


@pytest.mark.asyncio
async def test_pending_integration_requires_successful_connection_test(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.connector_runtime import resolve_connector
    from app.modules.integration_service import IntegrationNotReady
    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "not-ready")
        connection = await create_integration(
            session, organization_id=organization.id, actor_user_id=user.id,
            provider="custom_rest", name="Unverified API",
            base_url="http://127.0.0.1:8001",
            config={"auth_mode": "none"}, credentials={},
        )
        await session.commit()
        with pytest.raises(IntegrationNotReady):
            await resolve_connector(
                session, organization_id=organization.id,
                integration_id=connection.id,
            )
        _, connector = await resolve_connector(
            session, organization_id=organization.id,
            integration_id=connection.id, allow_unverified=True,
        )
        await connector.aclose()


@pytest.mark.asyncio
async def test_delete_integration_releases_quota_and_removes_credentials(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.integration_service import delete_integration
    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "delete")
        connection = await create_integration(
            session, organization_id=organization.id, actor_user_id=user.id,
            provider="custom_rest", name="Temporary API",
            base_url="http://127.0.0.1:8001",
            config={"auth_mode": "bearer"}, credentials={"token": "delete-me"},
        )
        connection_id = connection.id
        await session.commit()
        assert await delete_integration(
            session, organization_id=organization.id, integration_id=connection_id,
        ) == connection_id
        await session.commit()
        assert await session.get(IntegrationConnection, connection_id) is None
        replacement = await create_integration(
            session, organization_id=organization.id, actor_user_id=user.id,
            provider="custom_rest", name="Replacement API",
            base_url="http://127.0.0.1:8001",
            config={"auth_mode": "bearer"}, credentials={"token": "new-token"},
        )
        assert replacement.organization_id == organization.id


@pytest.mark.asyncio
async def test_connector_runtime_rechecks_operator_host_allowlist(
    test_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.connector_runtime import resolve_connector
    from app.modules.integration_service import IntegrationConfigurationError

    configure_integration(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_trial_org(session, "runtime-host-policy")
        connection = await create_integration(
            session, organization_id=organization.id, actor_user_id=user.id,
            provider="custom_rest", name="Policy API",
            base_url="http://127.0.0.1:8001",
            config={"auth_mode": "none"}, credentials={},
        )
        connection.status = "connected"
        await session.commit()
        monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "other.example.test")
        with pytest.raises(IntegrationConfigurationError):
            await resolve_connector(
                session, organization_id=organization.id,
                integration_id=connection.id,
            )
