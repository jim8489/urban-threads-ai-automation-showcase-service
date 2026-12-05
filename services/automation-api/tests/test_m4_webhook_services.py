import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.modules.billing_models import PlanEntitlement, PlanPrice, SubscriptionPlan
from app.modules.billing_service import create_trial_subscription
from app.modules.identity_models import User
from app.modules.integration_models import InboundWebhookEvent, OutboundWebhookSubscription, WebhookDelivery
from app.modules.models import Organization
from app.modules.webhook_security import signature_for_payload
from app.modules.webhook_service import (
    WebhookConfigurationError,
    accept_inbound_event,
    create_inbound_endpoint,
    create_outbound_subscription,
    deliver_due_webhooks,
    enqueue_webhook_event,
    process_inbound_inbox,
    read_inbound_event_payload,
)


def configure_m4(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.b64encode(b"w" * 32).decode("ascii")
    monkeypatch.setattr(settings, "integration_encryption_keys_raw", json.dumps({"v1": key}))
    monkeypatch.setattr(settings, "integration_active_encryption_key_id", "v1")
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "127.0.0.1,localhost,receiver.example.test")
    monkeypatch.setattr(settings, "webhook_signature_tolerance_seconds", 300)


async def create_identity(session: AsyncSession, slug: str) -> tuple[Organization, User]:
    org = Organization(name=f"Webhook {slug}", slug=f"webhook-{slug}")
    user = User(email=f"{slug}@example.test", display_name="Webhook Owner",
        password_hash="not-used", is_active=True, email_verified_at=datetime.now(UTC))
    plan = SubscriptionPlan(
        code=f"webhook-plan-{slug}", name="Webhook Test Plan",
        is_active=True, is_public=True, trial_days=14, sort_order=1,
    )
    plan.prices.append(PlanPrice(
        currency="USD", billing_interval="monthly", unit_amount_minor=1000,
        version=1, is_active=True,
    ))
    plan.entitlements.append(PlanEntitlement(
        entitlement_key="integrations", value_json=5,
    ))
    session.add_all([org, user, plan])
    await session.flush()
    await create_trial_subscription(
        session, organization_id=org.id, user_id=user.id,
        plan_code=plan.code, currency="USD", billing_interval="monthly",
    )
    await session.flush()
    return org, user


@pytest.mark.asyncio
async def test_inbound_event_is_signed_deduplicated_and_durable(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "inbox")
        endpoint, secret = await create_inbound_endpoint(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Commerce events", provider="custom_rest",
        )
        await session.commit()
        now = datetime.now(UTC)
        raw = b'{"order_id":"ORD-100","status":"created"}'
        timestamp = int(now.timestamp())
        signature = signature_for_payload(secret, timestamp, raw, event_id="evt-100", event_type="order.created")
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-100",
            event_type="order.created", timestamp_header=str(timestamp),
            signature_header=signature, raw_body=raw, now=now,
        )
        assert event is not None and duplicate is False
        assert event.payload_json.get("envelope") == "aes-256-gcm-v1"
        assert "order_id" not in str(event.payload_json)
        assert read_inbound_event_payload(event) == {"order_id": "ORD-100", "status": "created"}
        await session.commit()
        duplicate_event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-100",
            event_type="order.created", timestamp_header=str(timestamp),
            signature_header=signature, raw_body=raw, now=now,
        )
        assert duplicate_event is None and duplicate is True
        await session.commit()
        count = await session.scalar(select(func.count(InboundWebhookEvent.id)).where(
            InboundWebhookEvent.endpoint_id == endpoint.id))
        assert count == 1
        assert await process_inbound_inbox(session, limit=10) == 1
        saved = await session.get(InboundWebhookEvent, event.id)
        assert saved is not None and saved.status == "processed"


@pytest.mark.asyncio
async def test_inbound_event_rejects_tampered_signature(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    from app.modules.webhook_security import WebhookSignatureError
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "tamper")
        endpoint, _ = await create_inbound_endpoint(session, organization_id=organization.id,
            actor_user_id=user.id, name="Tamper endpoint", provider="custom_rest")
        await session.commit()
        now = datetime.now(UTC)
        with pytest.raises(WebhookSignatureError):
            await accept_inbound_event(session, endpoint_id=endpoint.id,
                provider_event_id="evt-bad", event_type="order.created",
                timestamp_header=str(int(now.timestamp())), signature_header="v1=bad",
                raw_body=b'{"safe":true}', now=now)


@pytest.mark.asyncio
async def test_outbox_is_idempotent_and_worker_delivers(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "outbox")
        subscription, secret = await create_outbound_subscription(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="CRM receiver", target_url="http://127.0.0.1:8080/hooks",
            event_types=["order.created"],
        )
        assert secret
        first = await enqueue_webhook_event(session, organization_id=organization.id,
            event_type="order.created", payload={"order_id": "ORD-1"}, idempotency_key="event-1")
        second = await enqueue_webhook_event(session, organization_id=organization.id,
            event_type="order.created", payload={"order_id": "ORD-1"}, idempotency_key="event-1")
        assert first == 1 and second == 0
        await session.commit()

    requests: list[httpx.Request] = []
    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["X-Webhook-Signature"].startswith("v1=")
        assert request.headers["X-Webhook-Event"] == "order.created"
        return httpx.Response(204)

    result = await deliver_due_webhooks(test_session_factory, limit=10, transport=httpx.MockTransport(handler))
    assert result == {"claimed": 1, "delivered": 1, "retried": 0, "dead_letter": 0}
    assert len(requests) == 1
    async with test_session_factory() as session:
        row = await session.scalar(select(WebhookDelivery).where(WebhookDelivery.subscription_id == subscription.id))
        assert row is not None and row.status == "delivered"
        assert "ORD-1" not in str(row.payload_json)


@pytest.mark.asyncio
async def test_outbox_retries_transient_server_error(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "retry")
        subscription, _ = await create_outbound_subscription(session,
            organization_id=organization.id, actor_user_id=user.id,
            name="Retry receiver", target_url="http://127.0.0.1:8080/hook",
            event_types=["ticket.created"])
        await enqueue_webhook_event(session, organization_id=organization.id,
            event_type="ticket.created", payload={"ticket": "T-1"}, idempotency_key="ticket-event-1")
        await session.commit()
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503)
    result = await deliver_due_webhooks(test_session_factory, limit=10, transport=httpx.MockTransport(handler))
    assert result["claimed"] == 1 and result["retried"] == 1
    async with test_session_factory() as session:
        row = await session.scalar(select(WebhookDelivery).where(WebhookDelivery.subscription_id == subscription.id))
        assert row is not None and row.status == "pending" and row.attempt_count == 1
        assert row.last_error_code == "http_503"


@pytest.mark.asyncio
async def test_outbound_webhook_rejects_unapproved_host(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "ssrf")
        with pytest.raises(WebhookConfigurationError):
            await create_outbound_subscription(session, organization_id=organization.id,
                actor_user_id=user.id, name="Unsafe", target_url="https://169.254.169.254/latest/meta-data",
                event_types=["order.created"])


@pytest.mark.asyncio
async def test_inbound_payload_is_encrypted_in_database(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "encrypted-inbound")
        endpoint, secret = await create_inbound_endpoint(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Encrypted endpoint", provider="custom_rest",
        )
        await session.commit()
        now = datetime.now(UTC)
        body = b'{"customer_email":"private@example.test"}'
        signature = signature_for_payload(secret, int(now.timestamp()), body, event_id="evt-private", event_type="customer.updated")
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-private",
            event_type="customer.updated", timestamp_header=str(int(now.timestamp())),
            signature_header=signature, raw_body=body, now=now,
        )
        assert event is not None and not duplicate
        assert "private@example.test" not in str(event.payload_json)
        assert read_inbound_event_payload(event) == {"customer_email": "private@example.test"}


@pytest.mark.asyncio
async def test_payload_retention_prunes_body_but_keeps_deduplication_record(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    from app.modules.integration_maintenance import prune_webhook_payloads
    from app.modules.webhook_service import read_inbound_event_payload

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "retention")
        endpoint, secret = await create_inbound_endpoint(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Retention endpoint", provider="custom_rest",
        )
        await session.commit()
        now = datetime.now(UTC) - timedelta(days=100)
        body = b'{"old":"private-payload"}'
        signature = signature_for_payload(secret, int(now.timestamp()), body, event_id="evt-retained", event_type="order.created")
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-retained",
            event_type="order.created", timestamp_header=str(int(now.timestamp())),
            signature_header=signature, raw_body=body, now=now,
        )
        assert event is not None and not duplicate
        event.status = "processed"
        event.processed_at = now
        await session.commit()
        counts = await prune_webhook_payloads(
            retention_days=90, batch_size=10,
            session_factory=test_session_factory,
        )
        assert counts["inbound_payloads_pruned"] == 1
        # Pruning commits through a separate session. Verify persisted state
        # using a fresh session rather than the stale SQLAlchemy identity map.
        async with test_session_factory() as verification_session:
            saved = await verification_session.get(InboundWebhookEvent, event.id)
            assert saved is not None
            assert read_inbound_event_payload(saved) == {}
        retry_now = datetime.now(UTC)
        retry_timestamp = int(retry_now.timestamp())
        duplicate_event, is_duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-retained",
            event_type="order.created", timestamp_header=str(retry_timestamp),
            signature_header=signature_for_payload(secret, retry_timestamp, body, event_id="evt-retained", event_type="order.created"),
            raw_body=body, now=retry_now,
        )
        assert duplicate_event is None and is_duplicate


@pytest.mark.asyncio
async def test_pruned_inbound_payload_cannot_be_replayed(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.integration_maintenance import prune_webhook_payloads
    from app.modules.webhook_service import WebhookConfigurationError, retry_inbound_event
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "expired-payload")
        endpoint, secret = await create_inbound_endpoint(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Expired endpoint", provider="custom_rest",
        )
        await session.commit()
        old_time = datetime.now(UTC) - timedelta(days=100)
        raw_body = b'{"order":"old"}'
        timestamp = int(old_time.timestamp())
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-expired",
            event_type="order.created", timestamp_header=str(timestamp),
            signature_header=signature_for_payload(secret, timestamp, raw_body, event_id="evt-expired", event_type="order.created"),
            raw_body=raw_body, now=old_time,
        )
        assert event is not None and not duplicate
        event.status = "failed"
        event.processed_at = old_time
        await session.commit()
        await prune_webhook_payloads(
            retention_days=90, batch_size=10,
            session_factory=test_session_factory,
        )
        with pytest.raises(WebhookConfigurationError):
            await retry_inbound_event(
                session, organization_id=organization.id, event_id=event.id,
            )


@pytest.mark.asyncio
async def test_payload_retention_prunes_empty_inbound_payload(
    test_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    from app.modules.integration_maintenance import prune_webhook_payloads

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "retention-empty")
        endpoint, secret = await create_inbound_endpoint(
            session,
            organization_id=organization.id,
            actor_user_id=user.id,
            name="Empty payload endpoint",
            provider="custom_rest",
        )
        await session.commit()

        old_time = datetime.now(UTC) - timedelta(days=100)
        body = b"{}"
        timestamp = int(old_time.timestamp())
        event, duplicate = await accept_inbound_event(
            session,
            endpoint_id=endpoint.id,
            provider_event_id="evt-empty-payload",
            event_type="order.created",
            timestamp_header=str(timestamp),
            signature_header=signature_for_payload(
                secret,
                timestamp,
                body,
                event_id="evt-empty-payload",
                event_type="order.created",
            ),
            raw_body=body,
            now=old_time,
        )

        assert event is not None and not duplicate
        event.status = "processed"
        event.processed_at = old_time
        await session.commit()

        counts = await prune_webhook_payloads(
            retention_days=90,
            session_factory=test_session_factory,
        )

        assert counts["inbound_payloads_pruned"] == 1
        assert counts["outbound_payloads_pruned"] == 0


@pytest.mark.parametrize("retention_days", [0, 6, 3651])
@pytest.mark.asyncio
async def test_payload_retention_rejects_invalid_retention_days(
    retention_days: int,
) -> None:
    from app.modules.integration_maintenance import prune_webhook_payloads

    with pytest.raises(ValueError):
        await prune_webhook_payloads(retention_days=retention_days)


@pytest.mark.asyncio
async def test_payload_retention_is_idempotent(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    from app.modules.integration_maintenance import prune_webhook_payloads

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "retention-idempotent")
        endpoint, secret = await create_inbound_endpoint(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Idempotent retention", provider="custom_rest",
        )
        await session.commit()
        old_time = datetime.now(UTC) - timedelta(days=100)
        body = b'{"retention":"test"}'
        timestamp = int(old_time.timestamp())
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint.id, provider_event_id="evt-retention-idempotent",
            event_type="order.created", timestamp_header=str(timestamp),
            signature_header=signature_for_payload(
                secret, timestamp, body, event_id="evt-retention-idempotent",
                event_type="order.created",
            ), raw_body=body, now=old_time,
        )
        assert event is not None and not duplicate
        event.status = "processed"
        event.processed_at = old_time
        await session.commit()
        first = await prune_webhook_payloads(
            retention_days=90, session_factory=test_session_factory,
        )
        second = await prune_webhook_payloads(
            retention_days=90, session_factory=test_session_factory,
        )
        assert first["inbound_payloads_pruned"] == 1
        assert second["inbound_payloads_pruned"] == 0


@pytest.mark.asyncio
async def test_outbox_rejects_idempotency_key_reuse_with_different_payload(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_m4(monkeypatch)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "outbox-conflict")
        await create_outbound_subscription(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Conflict receiver", target_url="http://127.0.0.1:8080/hook",
            event_types=["order.created"],
        )
        await enqueue_webhook_event(
            session, organization_id=organization.id,
            event_type="order.created", payload={"order_id": "ORD-1"},
            idempotency_key="same-key",
        )
        await session.commit()
        with pytest.raises(WebhookConfigurationError):
            await enqueue_webhook_event(
                session, organization_id=organization.id,
                event_type="order.created", payload={"order_id": "ORD-2"},
                idempotency_key="same-key",
            )
