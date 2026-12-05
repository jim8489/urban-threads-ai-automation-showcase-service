"""Subscription, plan catalog, billing and usage persistence models."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SubscriptionPlan(Base):
    """A product plan available to organizations."""

    __tablename__ = "subscription_plans"
    __table_args__ = (
        UniqueConstraint("code", name="uq_subscription_plans_code"),
        CheckConstraint(
            "code = lower(code) AND length(code) >= 2",
            name="ck_subscription_plans_code",
        ),
        CheckConstraint(
            "trial_days >= 0 AND trial_days <= 90",
            name="ck_subscription_plans_trial_days",
        ),
        CheckConstraint(
            "sort_order >= 0",
            name="ck_subscription_plans_sort_order",
        ),
        Index(
            "ix_subscription_plans_catalog",
            "is_active",
            "is_public",
            "sort_order",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    trial_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    prices: Mapped[list["PlanPrice"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )
    entitlements: Mapped[list["PlanEntitlement"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )


class PlanPrice(Base):
    """An immutable, versioned price for a plan and billing interval."""

    __tablename__ = "plan_prices"
    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "currency",
            "billing_interval",
            "version",
            name="uq_plan_prices_version",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_plan_prices_currency",
        ),
        CheckConstraint(
            "billing_interval IN ('monthly', 'yearly')",
            name="ck_plan_prices_interval",
        ),
        CheckConstraint(
            "unit_amount_minor >= 0",
            name="ck_plan_prices_amount",
        ),
        CheckConstraint("version >= 1", name="ck_plan_prices_version"),
        Index(
            "uq_plan_prices_active_currency_interval",
            "plan_id",
            "currency",
            "billing_interval",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    billing_interval: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    plan: Mapped["SubscriptionPlan"] = relationship(back_populates="prices")


class PlanEntitlement(Base):
    """A feature flag or quota value granted by a plan."""

    __tablename__ = "plan_entitlements"
    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "entitlement_key",
            name="uq_plan_entitlements_key",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subscription_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    entitlement_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    value_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    plan: Mapped["SubscriptionPlan"] = relationship(
        back_populates="entitlements"
    )


class OrganizationSubscription(Base):
    """A historical subscription record belonging to one organization.

    Plan, price and entitlement snapshots preserve the commercial terms
    accepted when this subscription was created.
    """

    __tablename__ = "organization_subscriptions"
    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('trialing', 'active', 'past_due', 'unpaid', 'paused', "
            "'canceled', 'expired', 'incomplete')",
            name="ck_org_subscription_status",
        ),
        CheckConstraint(
            "billing_interval IN ('monthly', 'yearly')",
            name="ck_org_subscription_interval",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_org_subscription_currency",
        ),
        CheckConstraint(
            "unit_amount_minor >= 0 AND price_version >= 1",
            name="ck_org_subscription_price",
        ),
        CheckConstraint(
            "current_period_end > current_period_start",
            name="ck_org_subscription_period",
        ),
        CheckConstraint(
            "(trial_started_at IS NULL AND trial_ends_at IS NULL) OR "
            "(trial_started_at IS NOT NULL AND trial_ends_at IS NOT NULL "
            "AND trial_ends_at > trial_started_at)",
            name="ck_org_subscription_trial_period",
        ),
        UniqueConstraint(
            "provider",
            "provider_subscription_reference",
            name="uq_org_subscription_provider_reference",
        ),
        Index(
            "ix_org_subscriptions_org_created",
            "organization_id",
            "created_at",
        ),
        Index(
            "uq_org_subscriptions_current",
            "organization_id",
            unique=True,
            postgresql_where=text(
                "status IN ('trialing', 'active', 'past_due', "
                "'unpaid', 'paused', 'incomplete')"
            ),
            sqlite_where=text(
                "status IN ('trialing', 'active', 'past_due', "
                "'unpaid', 'paused', 'incomplete')"
            ),
        ),
        Index(
            "uq_org_subscriptions_single_trial",
            "organization_id",
            unique=True,
            postgresql_where=text("trial_started_at IS NOT NULL"),
            sqlite_where=text("trial_started_at IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plan_price_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("plan_prices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="trialing"
    )
    plan_code_snapshot: Mapped[str] = mapped_column(
        String(60), nullable=False
    )
    plan_name_snapshot: Mapped[str] = mapped_column(
        String(120), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    billing_interval: Mapped[str] = mapped_column(
        String(16), nullable=False
    )
    unit_amount_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    price_version: Mapped[int] = mapped_column(Integer, nullable=False)
    entitlements_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )

    current_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    current_period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    trial_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trial_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    canceled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    grace_period_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    provider: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    provider_customer_reference: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    provider_subscription_reference: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class BillingProfile(Base):
    """Organization billing contact and address; no card data is stored."""

    __tablename__ = "billing_profiles"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", name="uq_billing_profiles_organization"
        ),
        CheckConstraint(
            "country_code IS NULL OR "
            "(length(country_code) = 2 AND country_code = upper(country_code))",
            name="ck_billing_profiles_country",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    billing_name: Mapped[str | None] = mapped_column(
        String(160), nullable=True
    )
    billing_email: Mapped[str | None] = mapped_column(
        String(320), nullable=True
    )
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tax_identifier: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    address_line_1: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    address_line_2: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    country_code: Mapped[str | None] = mapped_column(
        String(2), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Invoice(Base):
    """Issued invoice. Issued financial amounts are stored in minor units."""

    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("invoice_number", name="uq_invoices_number"),
        UniqueConstraint(
            "idempotency_key",
            name="uq_invoices_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('draft', 'open', 'paid', 'void', 'uncollectible')",
            name="ck_invoices_status",
        ),
        CheckConstraint(
            "billing_reason IN "
            "('manual', 'subscription_start', 'subscription_renewal')",
            name="ck_invoices_billing_reason",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_invoices_currency",
        ),
        CheckConstraint(
            "subtotal_minor >= 0 AND tax_minor >= 0 "
            "AND total_minor = subtotal_minor + tax_minor",
            name="ck_invoices_totals",
        ),
        CheckConstraint(
            "amount_paid_minor >= 0 AND amount_paid_minor <= total_minor",
            name="ck_invoices_amount_paid",
        ),
        CheckConstraint(
            "service_period_end IS NULL OR service_period_start IS NULL "
            "OR service_period_end > service_period_start",
            name="ck_invoices_service_period",
        ),
        Index(
            "ix_invoices_organization_created",
            "organization_id",
            "created_at",
        ),
        Index(
            "ix_invoices_subscription",
            "subscription_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    invoice_number: Mapped[str] = mapped_column(
        String(48), nullable=False
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    subscription_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="open"
    )
    billing_reason: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="manual",
        server_default="manual",
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(160),
        nullable=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    tax_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    total_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_paid_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    service_period_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    service_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    line_items: Mapped[list["InvoiceLineItem"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
        order_by="InvoiceLineItem.created_at",
    )


class InvoiceLineItem(Base):
    """A quantity and unit price captured on an issued invoice."""

    __tablename__ = "invoice_line_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_invoice_items_quantity"),
        CheckConstraint(
            "unit_amount_minor >= 0 AND total_amount_minor >= 0",
            name="ck_invoice_items_amounts",
        ),
        CheckConstraint(
            "total_amount_minor = quantity * unit_amount_minor",
            name="ck_invoice_items_total",
        ),
        Index("ix_invoice_line_items_invoice", "invoice_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    invoice_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    item_type: Mapped[str] = mapped_column(
        String(60), nullable=False, default="subscription", server_default="subscription"
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_amount_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    total_amount_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    invoice: Mapped["Invoice"] = relationship(back_populates="line_items")


class PaymentRecord(Base):
    """Provider-neutral payment record with organization-scoped idempotency."""

    __tablename__ = "payment_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name="uq_payment_records_org_idempotency",
        ),
        UniqueConstraint(
            "provider",
            "provider_reference",
            name="uq_payment_records_provider_reference",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'succeeded', 'failed', 'refunded', "
            "'partially_refunded')",
            name="ck_payment_records_status",
        ),
        CheckConstraint(
            "amount_minor > 0",
            name="ck_payment_records_amount",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_payment_records_currency",
        ),
        Index(
            "ix_payment_records_organization_created",
            "organization_id",
            "created_at",
        ),
        Index("ix_payment_records_invoice", "invoice_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending"
    )
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class UsageEvent(Base):
    """Immutable metering event, deduplicated within an organization."""

    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name="uq_usage_events_org_idempotency",
        ),
        CheckConstraint("quantity > 0", name="ck_usage_events_quantity"),
        CheckConstraint(
            "period_end > period_start",
            name="ck_usage_events_period",
        ),
        Index(
            "ix_usage_events_org_entitlement_period",
            "organization_id",
            "entitlement_key",
            "period_start",
        ),
        Index("ix_usage_events_created", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    subscription_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
    )
    entitlement_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(
        String(160), nullable=True
    )
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UsageCounter(Base):
    """Atomic per-organization, per-entitlement billing-period counter."""

    __tablename__ = "usage_counters"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "entitlement_key",
            "period_start",
            name="uq_usage_counters_period",
        ),
        CheckConstraint("quantity >= 0", name="ck_usage_counters_quantity"),
        CheckConstraint(
            "limit_snapshot IS NULL OR limit_snapshot >= 0",
            name="ck_usage_counters_limit",
        ),
        CheckConstraint(
            "period_end > period_start",
            name="ck_usage_counters_period",
        ),
        Index(
            "ix_usage_counters_organization_period",
            "organization_id",
            "period_start",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    subscription_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
    )
    entitlement_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    quantity: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    limit_snapshot: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
