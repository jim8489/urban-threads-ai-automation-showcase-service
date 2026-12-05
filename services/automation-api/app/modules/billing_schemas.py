"""Validated API schemas for plans, subscriptions and billing."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)


BillingInterval = Literal["monthly", "yearly"]


class PlanPriceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    currency: str
    billing_interval: BillingInterval
    unit_amount_minor: int
    version: int


class PlanCatalogRead(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None
    trial_days: int
    prices: list[PlanPriceRead]
    entitlements: dict[str, Any]


class SubscriptionRead(BaseModel):
    id: UUID
    status: str
    plan_code: str
    plan_name: str
    currency: str
    billing_interval: BillingInterval
    unit_amount_minor: int
    price_version: int
    entitlements: dict[str, Any]
    current_period_start: datetime
    current_period_end: datetime
    trial_started_at: datetime | None
    trial_ends_at: datetime | None
    cancel_at_period_end: bool
    canceled_at: datetime | None
    ended_at: datetime | None
    grace_period_ends_at: datetime | None
    created_at: datetime

    @classmethod
    def from_subscription(cls, subscription: Any) -> "SubscriptionRead":
        return cls(
            id=subscription.id,
            status=subscription.status,
            plan_code=subscription.plan_code_snapshot,
            plan_name=subscription.plan_name_snapshot,
            currency=subscription.currency,
            billing_interval=subscription.billing_interval,
            unit_amount_minor=subscription.unit_amount_minor,
            price_version=subscription.price_version,
            entitlements=subscription.entitlements_snapshot,
            current_period_start=subscription.current_period_start,
            current_period_end=subscription.current_period_end,
            trial_started_at=subscription.trial_started_at,
            trial_ends_at=subscription.trial_ends_at,
            cancel_at_period_end=subscription.cancel_at_period_end,
            canceled_at=subscription.canceled_at,
            ended_at=subscription.ended_at,
            grace_period_ends_at=subscription.grace_period_ends_at,
            created_at=subscription.created_at,
        )


class TrialStartRequest(BaseModel):
    plan_code: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9-]+$")
    currency: str = Field(min_length=3, max_length=3)
    billing_interval: BillingInterval = "monthly"

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Currency must be a three-letter ISO-style code.")
        return normalized


class SubscriptionCancelRequest(BaseModel):
    at_period_end: bool = True


class BillingProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    billing_name: str | None
    billing_email: EmailStr | None
    phone: str | None
    tax_identifier: str | None
    address_line_1: str | None
    address_line_2: str | None
    city: str | None
    region: str | None
    postal_code: str | None
    country_code: str | None
    created_at: datetime
    updated_at: datetime


class BillingProfileUpdate(BaseModel):
    billing_name: str | None = Field(default=None, max_length=160)
    billing_email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    tax_identifier: str | None = Field(default=None, max_length=100)
    address_line_1: str | None = Field(default=None, max_length=200)
    address_line_2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=30)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)

    @field_validator(
        "billing_name",
        "phone",
        "tax_identifier",
        "address_line_1",
        "address_line_2",
        "city",
        "region",
        "postal_code",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("country_code")
    @classmethod
    def normalize_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("Country code must contain two letters.")
        return normalized


class InvoiceLineItemCreate(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    item_type: str = Field(default="subscription", min_length=1, max_length=60)
    quantity: int = Field(default=1, ge=1, le=1_000_000)
    unit_amount_minor: int = Field(ge=0)
    details_json: dict[str, Any] = Field(default_factory=dict)


class InvoiceLineItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    description: str
    item_type: str
    quantity: int
    unit_amount_minor: int
    total_amount_minor: int


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_number: str
    organization_id: UUID
    subscription_id: UUID | None
    status: str
    billing_reason: str
    currency: str
    subtotal_minor: int
    tax_minor: int
    total_minor: int
    amount_paid_minor: int
    service_period_start: datetime | None
    service_period_end: datetime | None
    issued_at: datetime
    due_at: datetime | None
    paid_at: datetime | None
    created_at: datetime
    line_items: list[InvoiceLineItemRead]


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    invoice_id: UUID | None
    provider: str
    provider_reference: str | None
    amount_minor: int
    currency: str
    status: str
    created_at: datetime
    processed_at: datetime | None


class UsageCounterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    entitlement_key: str
    period_start: datetime
    period_end: datetime
    quantity: int
    limit_snapshot: int | None


class UsageSummaryRead(BaseModel):
    subscription: SubscriptionRead | None
    entitlements: dict[str, Any]
    counters: list[UsageCounterRead]


class PaidSubscriptionStartRequest(BaseModel):
    """Request an initial paid subscription and its first invoice."""

    plan_code: str = Field(
        min_length=2,
        max_length=60,
        pattern=r"^[a-z0-9-]+$",
    )
    currency: str = Field(min_length=3, max_length=3)
    billing_interval: BillingInterval = "monthly"

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError(
                "Currency must be a three-letter currency code."
            )
        return normalized


class SubscriptionStartResponse(BaseModel):
    """Subscription and invoice created by a paid-plan request."""

    subscription: SubscriptionRead
    invoice: InvoiceRead
    payment_required: bool
    message: str
