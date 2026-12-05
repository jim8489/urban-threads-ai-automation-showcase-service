"""Add tenant integration registry and durable webhook inbox/outbox.

Revision ID: e4b8c2d91a60
Revises: d2a6c8e4f1b3
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b8c2d91a60"
down_revision: str | None = "d2a6c8e4f1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_connections",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("status", sa.String(24), server_default="pending", nullable=False),
        sa.Column("config_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("credentials_key_id", sa.String(80), nullable=True),
        sa.Column("credentials_nonce", sa.String(64), nullable=True),
        sa.Column("credentials_ciphertext", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_user_id", sa.UUID(), nullable=True),
        sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('pending','connected','error','disabled','reauth_required')", name="ck_integration_connections_status"),
        sa.CheckConstraint("length(provider) BETWEEN 2 AND 60", name="ck_integration_connections_provider"),
        sa.CheckConstraint("length(name) BETWEEN 2 AND 120", name="ck_integration_connections_name"),
        sa.CheckConstraint("version >= 1", name="ck_integration_connections_version"),
        sa.CheckConstraint("(credentials_ciphertext IS NULL AND credentials_nonce IS NULL AND credentials_key_id IS NULL) OR (credentials_ciphertext IS NOT NULL AND credentials_nonce IS NOT NULL AND credentials_key_id IS NOT NULL)", name="ck_integration_connections_credentials_envelope"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_integration_connections_org_name"),
    )
    op.create_index("ix_integration_connections_org_status", "integration_connections", ["organization_id", "status"])
    op.create_index("ix_integration_connections_provider_status", "integration_connections", ["provider", "status"])

    op.create_table(
        "inbound_webhook_endpoints",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("secret_key_id", sa.String(80), nullable=False),
        sa.Column("secret_nonce", sa.String(64), nullable=False),
        sa.Column("secret_ciphertext", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_inbound_webhook_endpoints_status"),
        sa.CheckConstraint("version >= 1", name="ck_inbound_webhook_endpoints_version"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_inbound_webhook_endpoints_org_name"),
    )
    op.create_index("ix_inbound_webhook_endpoints_org_status", "inbound_webhook_endpoints", ["organization_id", "status"])

    op.create_table(
        "inbound_webhook_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("endpoint_id", sa.UUID(), nullable=False),
        sa.Column("provider_event_id", sa.String(200), nullable=False),
        sa.Column("event_type", sa.String(160), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), server_default="received", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error_code", sa.String(80), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('received','processing','processed','failed','ignored')", name="ck_inbound_webhook_events_status"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_inbound_webhook_events_attempts"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["endpoint_id"], ["inbound_webhook_endpoints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint_id", "provider_event_id", name="uq_inbound_webhook_events_endpoint_event"),
    )
    op.create_index("ix_inbound_webhook_events_org_received", "inbound_webhook_events", ["organization_id", "received_at"])
    op.create_index("ix_inbound_webhook_events_endpoint_received", "inbound_webhook_events", ["endpoint_id", "received_at"])
    op.create_index("ix_inbound_webhook_events_status_received", "inbound_webhook_events", ["status", "received_at"])
    op.create_index("ix_inbound_webhook_events_due", "inbound_webhook_events", ["status", "next_attempt_at"])

    op.create_table(
        "outbound_webhook_subscriptions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("target_url", sa.String(500), nullable=False),
        sa.Column("event_types", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("secret_key_id", sa.String(80), nullable=False),
        sa.Column("secret_nonce", sa.String(64), nullable=False),
        sa.Column("secret_ciphertext", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_outbound_webhook_subscriptions_status"),
        sa.CheckConstraint("version >= 1", name="ck_outbound_webhook_subscriptions_version"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_outbound_webhook_subscriptions_org_name"),
    )
    op.create_index("ix_outbound_webhook_subscriptions_org_status", "outbound_webhook_subscriptions", ["organization_id", "status"])

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("subscription_id", sa.UUID(), nullable=False),
        sa.Column("event_id", sa.String(200), nullable=False),
        sa.Column("event_type", sa.String(160), nullable=False),
        sa.Column("idempotency_key", sa.String(180), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status_code", sa.Integer(), nullable=True),
        sa.Column("last_error_code", sa.String(80), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('pending','processing','delivered','dead_letter')", name="ck_webhook_deliveries_status"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_webhook_deliveries_attempts"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["outbound_webhook_subscriptions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subscription_id", "idempotency_key", name="uq_webhook_deliveries_subscription_idempotency"),
    )
    op.create_index("ix_webhook_deliveries_due", "webhook_deliveries", ["status", "next_attempt_at"])
    op.create_index("ix_webhook_deliveries_org_created", "webhook_deliveries", ["organization_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_webhook_deliveries_org_created", table_name="webhook_deliveries")
    op.drop_index("ix_webhook_deliveries_due", table_name="webhook_deliveries")
    op.drop_table("webhook_deliveries")
    op.drop_index("ix_outbound_webhook_subscriptions_org_status", table_name="outbound_webhook_subscriptions")
    op.drop_table("outbound_webhook_subscriptions")
    op.drop_index("ix_inbound_webhook_events_due", table_name="inbound_webhook_events")
    op.drop_index("ix_inbound_webhook_events_status_received", table_name="inbound_webhook_events")
    op.drop_index("ix_inbound_webhook_events_endpoint_received", table_name="inbound_webhook_events")
    op.drop_index("ix_inbound_webhook_events_org_received", table_name="inbound_webhook_events")
    op.drop_table("inbound_webhook_events")
    op.drop_index("ix_inbound_webhook_endpoints_org_status", table_name="inbound_webhook_endpoints")
    op.drop_table("inbound_webhook_endpoints")
    op.drop_index("ix_integration_connections_provider_status", table_name="integration_connections")
    op.drop_index("ix_integration_connections_org_status", table_name="integration_connections")
    op.drop_table("integration_connections")
