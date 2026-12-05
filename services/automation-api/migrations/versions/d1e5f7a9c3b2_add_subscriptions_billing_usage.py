"""Add organization subscriptions, billing records and usage metering.

Revision ID: d1e5f7a9c3b2
Revises: c7f4a1d9e2b6
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "d1e5f7a9c3b2"
down_revision: str | None = "c7f4a1d9e2b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "organization_subscriptions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("plan_id", sa.UUID(), nullable=False),
        sa.Column("plan_price_id", sa.UUID(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("plan_code_snapshot", sa.String(length=60), nullable=False),
        sa.Column("plan_name_snapshot", sa.String(length=120), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("billing_interval", sa.String(length=16), nullable=False),
        sa.Column("unit_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("price_version", sa.Integer(), nullable=False),
        sa.Column("entitlements_snapshot", sa.JSON(), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trial_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "cancel_at_period_end",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "grace_period_ends_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("provider", sa.String(length=40), nullable=True),
        sa.Column(
            "provider_customer_reference",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "provider_subscription_reference",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('trialing', 'active', 'past_due', 'unpaid', "
            "'paused', 'canceled', 'expired', 'incomplete')",
            name="ck_org_subscription_status",
        ),
        sa.CheckConstraint(
            "billing_interval IN ('monthly', 'yearly')",
            name="ck_org_subscription_interval",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_org_subscription_currency",
        ),
        sa.CheckConstraint(
            "unit_amount_minor >= 0 AND price_version >= 1",
            name="ck_org_subscription_price",
        ),
        sa.CheckConstraint(
            "current_period_end > current_period_start",
            name="ck_org_subscription_period",
        ),
        sa.CheckConstraint(
            "(trial_started_at IS NULL AND trial_ends_at IS NULL) OR "
            "(trial_started_at IS NOT NULL AND trial_ends_at IS NOT NULL "
            "AND trial_ends_at > trial_started_at)",
            name="ck_org_subscription_trial_period",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["subscription_plans.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"],
            ["plan_prices.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider",
            "provider_subscription_reference",
            name="uq_org_subscription_provider_reference",
        ),
    )

    op.create_index(
        "ix_org_subscriptions_org_created",
        "organization_subscriptions",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "uq_org_subscriptions_current",
        "organization_subscriptions",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('trialing', 'active', 'past_due', "
            "'unpaid', 'paused', 'incomplete')"
        ),
        sqlite_where=sa.text(
            "status IN ('trialing', 'active', 'past_due', "
            "'unpaid', 'paused', 'incomplete')"
        ),
    )
    op.create_index(
        "uq_org_subscriptions_single_trial",
        "organization_subscriptions",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("trial_started_at IS NOT NULL"),
        sqlite_where=sa.text("trial_started_at IS NOT NULL"),
    )

    op.create_table(
        "billing_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("billing_name", sa.String(length=160), nullable=True),
        sa.Column("billing_email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("tax_identifier", sa.String(length=100), nullable=True),
        sa.Column("address_line_1", sa.String(length=200), nullable=True),
        sa.Column("address_line_2", sa.String(length=200), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("region", sa.String(length=100), nullable=True),
        sa.Column("postal_code", sa.String(length=30), nullable=True),
        sa.Column("country_code", sa.String(length=2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "country_code IS NULL OR "
            "(length(country_code) = 2 AND country_code = upper(country_code))",
            name="ck_billing_profiles_country",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            name="uq_billing_profiles_organization",
        ),
    )

    op.create_table(
        "usage_counters",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("subscription_id", sa.UUID(), nullable=True),
        sa.Column("entitlement_key", sa.String(length=100), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "quantity",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("limit_snapshot", sa.BigInteger(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity >= 0",
            name="ck_usage_counters_quantity",
        ),
        sa.CheckConstraint(
            "limit_snapshot IS NULL OR limit_snapshot >= 0",
            name="ck_usage_counters_limit",
        ),
        sa.CheckConstraint(
            "period_end > period_start",
            name="ck_usage_counters_period",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["organization_subscriptions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "entitlement_key",
            "period_start",
            name="uq_usage_counters_period",
        ),
    )

    op.create_index(
        "ix_usage_counters_organization_period",
        "usage_counters",
        ["organization_id", "period_start"],
    )

    op.create_table(
        "usage_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("subscription_id", sa.UUID(), nullable=True),
        sa.Column("entitlement_key", sa.String(length=100), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("source", sa.String(length=60), nullable=False),
        sa.Column("external_reference", sa.String(length=160), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity > 0",
            name="ck_usage_events_quantity",
        ),
        sa.CheckConstraint(
            "period_end > period_start",
            name="ck_usage_events_period",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["organization_subscriptions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name="uq_usage_events_org_idempotency",
        ),
    )

    op.create_index(
        "ix_usage_events_org_entitlement_period",
        "usage_events",
        ["organization_id", "entitlement_key", "period_start"],
    )
    op.create_index(
        "ix_usage_events_created",
        "usage_events",
        ["created_at"],
    )

    op.create_table(
        "invoices",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("invoice_number", sa.String(length=48), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("subscription_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("subtotal_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "tax_minor",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "amount_paid_minor",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "service_period_start",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "service_period_end",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'paid', 'void', 'uncollectible')",
            name="ck_invoices_status",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_invoices_currency",
        ),
        sa.CheckConstraint(
            "subtotal_minor >= 0 AND tax_minor >= 0 "
            "AND total_minor = subtotal_minor + tax_minor",
            name="ck_invoices_totals",
        ),
        sa.CheckConstraint(
            "amount_paid_minor >= 0 AND amount_paid_minor <= total_minor",
            name="ck_invoices_amount_paid",
        ),
        sa.CheckConstraint(
            "service_period_end IS NULL OR service_period_start IS NULL "
            "OR service_period_end > service_period_start",
            name="ck_invoices_service_period",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["organization_subscriptions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "invoice_number",
            name="uq_invoices_number",
        ),
    )

    op.create_index(
        "ix_invoices_organization_created",
        "invoices",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_invoices_subscription",
        "invoices",
        ["subscription_id"],
    )

    op.create_table(
        "invoice_line_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column(
            "item_type",
            sa.String(length=60),
            server_default="subscription",
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("total_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "details_json",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity >= 1",
            name="ck_invoice_items_quantity",
        ),
        sa.CheckConstraint(
            "unit_amount_minor >= 0 AND total_amount_minor >= 0",
            name="ck_invoice_items_amounts",
        ),
        sa.CheckConstraint(
            "total_amount_minor = quantity * unit_amount_minor",
            name="ck_invoice_items_total",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_invoice_line_items_invoice",
        "invoice_line_items",
        ["invoice_id"],
    )

    op.create_table(
        "payment_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column(
            "provider_reference",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "details_json",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', "
            "'refunded', 'partially_refunded')",
            name="ck_payment_records_status",
        ),
        sa.CheckConstraint(
            "amount_minor > 0",
            name="ck_payment_records_amount",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_payment_records_currency",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name="uq_payment_records_org_idempotency",
        ),
        sa.UniqueConstraint(
            "provider",
            "provider_reference",
            name="uq_payment_records_provider_reference",
        ),
    )

    op.create_index(
        "ix_payment_records_organization_created",
        "payment_records",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_payment_records_invoice",
        "payment_records",
        ["invoice_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_payment_records_invoice",
        table_name="payment_records",
    )
    op.drop_index(
        "ix_payment_records_organization_created",
        table_name="payment_records",
    )
    op.drop_table("payment_records")

    op.drop_index(
        "ix_invoice_line_items_invoice",
        table_name="invoice_line_items",
    )
    op.drop_table("invoice_line_items")

    op.drop_index(
        "ix_invoices_subscription",
        table_name="invoices",
    )
    op.drop_index(
        "ix_invoices_organization_created",
        table_name="invoices",
    )
    op.drop_table("invoices")

    op.drop_index(
        "ix_usage_events_created",
        table_name="usage_events",
    )
    op.drop_index(
        "ix_usage_events_org_entitlement_period",
        table_name="usage_events",
    )
    op.drop_table("usage_events")

    op.drop_index(
        "ix_usage_counters_organization_period",
        table_name="usage_counters",
    )
    op.drop_table("usage_counters")

    op.drop_table("billing_profiles")

    op.drop_index(
        "uq_org_subscriptions_single_trial",
        table_name="organization_subscriptions",
    )
    op.drop_index(
        "uq_org_subscriptions_current",
        table_name="organization_subscriptions",
    )
    op.drop_index(
        "ix_org_subscriptions_org_created",
        table_name="organization_subscriptions",
    )
    op.drop_table("organization_subscriptions")
