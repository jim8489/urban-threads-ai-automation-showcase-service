"""Tenant-scoped integration and webhook persistence models."""
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String,
    Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class IntegrationConnection(Base):
    """An API connection owned by exactly one organization."""

    __tablename__ = "integration_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_integration_connections_org_name"),
        CheckConstraint("status IN ('pending','connected','error','disabled','reauth_required')", name="ck_integration_connections_status"),
        CheckConstraint("length(provider) BETWEEN 2 AND 60", name="ck_integration_connections_provider"),
        CheckConstraint("length(name) BETWEEN 2 AND 120", name="ck_integration_connections_name"),
        CheckConstraint("version >= 1", name="ck_integration_connections_version"),
        CheckConstraint(
            "(credentials_ciphertext IS NULL AND credentials_nonce IS NULL AND credentials_key_id IS NULL) OR "
            "(credentials_ciphertext IS NOT NULL AND credentials_nonce IS NOT NULL AND credentials_key_id IS NOT NULL)",
            name="ck_integration_connections_credentials_envelope",
        ),
        Index("ix_integration_connections_org_status", "organization_id", "status"),
        Index("ix_integration_connections_provider_status", "provider", "status"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", server_default="pending")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    credentials_key_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    credentials_nonce: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credentials_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    created_by_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InboundWebhookEndpoint(Base):
    """A tenant-owned endpoint accepting signed upstream events."""

    __tablename__ = "inbound_webhook_endpoints"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_inbound_webhook_endpoints_org_name"),
        CheckConstraint("status IN ('active','disabled')", name="ck_inbound_webhook_endpoints_status"),
        CheckConstraint("version >= 1", name="ck_inbound_webhook_endpoints_version"),
        Index("ix_inbound_webhook_endpoints_org_status", "organization_id", "status"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    secret_key_id: Mapped[str] = mapped_column(String(80), nullable=False)
    secret_nonce: Mapped[str] = mapped_column(String(64), nullable=False)
    secret_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_by_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InboundWebhookEvent(Base):
    """Durable, deduplicated inbound webhook inbox record."""

    __tablename__ = "inbound_webhook_events"
    __table_args__ = (
        UniqueConstraint("endpoint_id", "provider_event_id", name="uq_inbound_webhook_events_endpoint_event"),
        CheckConstraint("status IN ('received','processing','processed','failed','ignored')", name="ck_inbound_webhook_events_status"),
        CheckConstraint("attempt_count >= 0", name="ck_inbound_webhook_events_attempts"),
        Index("ix_inbound_webhook_events_org_received", "organization_id", "received_at"),
        Index("ix_inbound_webhook_events_endpoint_received", "endpoint_id", "received_at"),
        Index("ix_inbound_webhook_events_status_received", "status", "received_at"),
        Index("ix_inbound_webhook_events_due", "status", "next_attempt_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    endpoint_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("inbound_webhook_endpoints.id", ondelete="CASCADE"), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(160), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="received", server_default="received")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OutboundWebhookSubscription(Base):
    """A tenant-owned destination receiving signed platform events."""

    __tablename__ = "outbound_webhook_subscriptions"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_outbound_webhook_subscriptions_org_name"),
        CheckConstraint("status IN ('active','disabled')", name="ck_outbound_webhook_subscriptions_status"),
        CheckConstraint("version >= 1", name="ck_outbound_webhook_subscriptions_version"),
        Index("ix_outbound_webhook_subscriptions_org_status", "organization_id", "status"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_url: Mapped[str] = mapped_column(String(500), nullable=False)
    event_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    secret_key_id: Mapped[str] = mapped_column(String(80), nullable=False)
    secret_nonce: Mapped[str] = mapped_column(String(64), nullable=False)
    secret_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_by_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class WebhookDelivery(Base):
    """Transactional outbox record for one destination and event."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("subscription_id", "idempotency_key", name="uq_webhook_deliveries_subscription_idempotency"),
        CheckConstraint("status IN ('pending','processing','delivered','dead_letter')", name="ck_webhook_deliveries_status"),
        CheckConstraint("attempt_count >= 0", name="ck_webhook_deliveries_attempts"),
        Index("ix_webhook_deliveries_due", "status", "next_attempt_at"),
        Index("ix_webhook_deliveries_org_created", "organization_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    subscription_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("outbound_webhook_subscriptions.id", ondelete="CASCADE"), nullable=False)
    event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(160), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(180), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
