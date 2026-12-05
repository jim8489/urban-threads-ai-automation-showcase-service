"""Subscription lifecycle, invoice creation and payment application."""

import calendar
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.audit_service import record_audit_event
from app.modules.billing_models import (
    Invoice,
    InvoiceLineItem,
    OrganizationSubscription,
    PaymentRecord,
    PlanPrice,
    SubscriptionPlan,
)
from app.modules.billing_schemas import InvoiceLineItemCreate
from app.modules.models import Organization


CURRENT_SUBSCRIPTION_STATUSES = (
    "trialing",
    "active",
    "past_due",
    "unpaid",
    "paused",
    "incomplete",
)


class BillingDomainError(Exception):
    """Base exception for expected billing-domain failures."""


class PlanUnavailable(BillingDomainError):
    """The requested plan is not available."""


class PlanPriceUnavailable(BillingDomainError):
    """No active price exists for the selected currency and interval."""


class BillingConflict(BillingDomainError):
    """A requested billing transition conflicts with current state."""


class PaymentConflict(BillingDomainError):
    """A payment conflicts with an invoice or idempotency record."""


def normalize_utc(value: datetime) -> datetime:
    """Normalize SQLite-naive and PostgreSQL-aware datetimes to UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def add_calendar_months(anchor: datetime, months: int) -> datetime:
    """Add calendar months while preserving the original day when possible.

    Example: Jan 31 -> Feb 28 -> Mar 31.
    """

    month_index = anchor.year * 12 + (anchor.month - 1) + months
    year, zero_based_month = divmod(month_index, 12)
    month = zero_based_month + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])

    return anchor.replace(
        year=year,
        month=month,
        day=day,
    )


def add_billing_interval(
    start: datetime,
    billing_interval: str,
) -> datetime:
    """Calculate the next billing period boundary."""

    if billing_interval == "monthly":
        return add_calendar_months(start, 1)
    if billing_interval == "yearly":
        return add_calendar_months(start, 12)

    raise BillingConflict("Unsupported billing interval.")


async def get_current_subscription(
    session: AsyncSession,
    organization_id: UUID,
    *,
    lock: bool = False,
) -> OrganizationSubscription | None:
    statement = (
        select(OrganizationSubscription)
        .where(
            OrganizationSubscription.organization_id == organization_id,
            OrganizationSubscription.status.in_(
                CURRENT_SUBSCRIPTION_STATUSES
            ),
        )
        .order_by(OrganizationSubscription.created_at.desc())
        .limit(1)
    )

    if lock:
        statement = statement.with_for_update()

    return await session.scalar(statement)


async def list_public_plans(
    session: AsyncSession,
) -> list[SubscriptionPlan]:
    """Return active public plans with at least one active price."""

    result = await session.scalars(
        select(SubscriptionPlan)
        .options(
            selectinload(SubscriptionPlan.prices),
            selectinload(SubscriptionPlan.entitlements),
        )
        .where(
            SubscriptionPlan.is_active.is_(True),
            SubscriptionPlan.is_public.is_(True),
        )
        .order_by(
            SubscriptionPlan.sort_order,
            SubscriptionPlan.name,
        )
    )

    return [
        plan
        for plan in result.all()
        if any(price.is_active for price in plan.prices)
    ]


async def _get_organization_for_update(
    session: AsyncSession,
    organization_id: UUID,
) -> Organization:
    organization = await session.scalar(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
    )

    if organization is None:
        raise BillingConflict("The organization does not exist.")

    return organization


async def _get_public_plan_and_price(
    session: AsyncSession,
    *,
    plan_code: str,
    currency: str,
    billing_interval: str,
) -> tuple[SubscriptionPlan, PlanPrice]:
    plan = await session.scalar(
        select(SubscriptionPlan)
        .options(
            selectinload(SubscriptionPlan.prices),
            selectinload(SubscriptionPlan.entitlements),
        )
        .where(SubscriptionPlan.code == plan_code)
    )

    if plan is None or not plan.is_active or not plan.is_public:
        raise PlanUnavailable("The selected plan is not available.")

    price = next(
        (
            item
            for item in plan.prices
            if item.is_active
            and item.currency == currency
            and item.billing_interval == billing_interval
        ),
        None,
    )

    if price is None:
        raise PlanPriceUnavailable(
            "The selected plan has no active price for that currency "
            "and billing interval."
        )

    return plan, price


def _snapshot_entitlements(plan: SubscriptionPlan) -> dict[str, Any]:
    return {
        item.entitlement_key: item.value_json
        for item in plan.entitlements
    }


async def create_trial_subscription(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    plan_code: str,
    currency: str,
    billing_interval: str,
    now: datetime | None = None,
) -> OrganizationSubscription:
    """Create the one permitted trial for an organization."""

    await _get_organization_for_update(session, organization_id)

    current = await get_current_subscription(
        session,
        organization_id,
        lock=True,
    )
    if current is not None:
        raise BillingConflict(
            "This organization already has a current subscription."
        )

    plan, price = await _get_public_plan_and_price(
        session,
        plan_code=plan_code,
        currency=currency,
        billing_interval=billing_interval,
    )

    if plan.trial_days <= 0:
        raise BillingConflict(
            "The selected plan does not include a self-service trial."
        )

    previous_trial = await session.scalar(
        select(OrganizationSubscription.id)
        .where(
            OrganizationSubscription.organization_id == organization_id,
            OrganizationSubscription.trial_started_at.is_not(None),
        )
        .limit(1)
    )

    if previous_trial is not None:
        raise BillingConflict(
            "This organization has already used its trial."
        )

    started_at = normalize_utc(now or datetime.now(UTC))
    trial_ends_at = started_at + timedelta(days=plan.trial_days)

    subscription = OrganizationSubscription(
        organization_id=organization_id,
        plan_id=plan.id,
        plan_price_id=price.id,
        created_by_user_id=user_id,
        status="trialing",
        plan_code_snapshot=plan.code,
        plan_name_snapshot=plan.name,
        currency=price.currency,
        billing_interval=price.billing_interval,
        unit_amount_minor=price.unit_amount_minor,
        price_version=price.version,
        entitlements_snapshot=_snapshot_entitlements(plan),
        current_period_start=started_at,
        current_period_end=trial_ends_at,
        trial_started_at=started_at,
        trial_ends_at=trial_ends_at,
    )

    session.add(subscription)

    record_audit_event(
        session,
        action="billing.subscription.trial_started",
        actor_user_id=user_id,
        organization_id=organization_id,
        resource_type="organization_subscription",
        details={
            "plan_code": plan.code,
            "currency": price.currency,
            "billing_interval": price.billing_interval,
            "trial_days": plan.trial_days,
        },
    )

    await session.flush()
    return subscription


async def create_paid_subscription(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    plan_code: str,
    currency: str,
    billing_interval: str,
    now: datetime | None = None,
) -> tuple[OrganizationSubscription, Invoice]:
    """Create an incomplete subscription and its initial invoice.

    The subscription is not usable until a trusted backend process
    records a fully confirmed payment against the invoice.

    Repeating the same request while its initial invoice is still pending
    returns the existing subscription and invoice.
    """

    await _get_organization_for_update(session, organization_id)

    current = await get_current_subscription(
        session,
        organization_id,
        lock=True,
    )

    if current is not None:
        if (
            current.status == "incomplete"
            and current.plan_code_snapshot == plan_code
            and current.currency == currency
            and current.billing_interval == billing_interval
        ):
            existing_invoice = await session.scalar(
                select(Invoice)
                .options(selectinload(Invoice.line_items))
                .where(
                    Invoice.organization_id == organization_id,
                    Invoice.subscription_id == current.id,
                    Invoice.billing_reason == "subscription_start",
                )
                .order_by(Invoice.created_at.desc())
                .limit(1)
            )

            if existing_invoice is not None:
                return current, existing_invoice

        raise BillingConflict(
            "This organization already has a current subscription. "
            "Resolve or cancel it before starting another."
        )

    plan, price = await _get_public_plan_and_price(
        session,
        plan_code=plan_code,
        currency=currency,
        billing_interval=billing_interval,
    )

    started_at = normalize_utc(now or datetime.now(UTC))
    period_end = add_billing_interval(started_at, price.billing_interval)

    subscription = OrganizationSubscription(
        organization_id=organization_id,
        plan_id=plan.id,
        plan_price_id=price.id,
        created_by_user_id=user_id,
        status="incomplete",
        plan_code_snapshot=plan.code,
        plan_name_snapshot=plan.name,
        currency=price.currency,
        billing_interval=price.billing_interval,
        unit_amount_minor=price.unit_amount_minor,
        price_version=price.version,
        entitlements_snapshot=_snapshot_entitlements(plan),
        current_period_start=started_at,
        current_period_end=period_end,
    )

    session.add(subscription)
    await session.flush()

    invoice = await create_invoice(
        session,
        organization_id=organization_id,
        subscription_id=subscription.id,
        currency=price.currency,
        service_period_start=started_at,
        service_period_end=period_end,
        due_at=started_at + timedelta(days=7),
        actor_user_id=user_id,
        billing_reason="subscription_start",
        idempotency_key=f"subscription-start:{subscription.id}",
        line_items=[
            InvoiceLineItemCreate(
                description=f"{plan.name} subscription",
                item_type="subscription",
                quantity=1,
                unit_amount_minor=price.unit_amount_minor,
                details_json={
                    "plan_code": plan.code,
                    "price_version": price.version,
                    "billing_interval": price.billing_interval,
                },
            )
        ],
    )

    # Zero-priced plans can be activated without fabricating a payment.
    if invoice.total_minor == 0:
        invoice.status = "paid"
        invoice.amount_paid_minor = 0
        invoice.paid_at = started_at
        subscription.status = "active"

    record_audit_event(
        session,
        action="billing.subscription.purchase_started",
        actor_user_id=user_id,
        organization_id=organization_id,
        resource_type="organization_subscription",
        resource_id=str(subscription.id),
        details={
            "plan_code": plan.code,
            "invoice_id": str(invoice.id),
            "amount_minor": invoice.total_minor,
            "currency": invoice.currency,
        },
    )

    await session.flush()
    return subscription, invoice


async def cancel_subscription(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    at_period_end: bool,
    now: datetime | None = None,
) -> OrganizationSubscription:
    """Schedule or immediately apply cancellation."""

    subscription = await get_current_subscription(
        session,
        organization_id,
        lock=True,
    )

    if subscription is None or subscription.status not in {
        "incomplete",
        "trialing",
        "active",
        "past_due",
        "unpaid",
    }:
        raise BillingConflict("There is no cancellable subscription.")

    current_time = normalize_utc(now or datetime.now(UTC))

    if subscription.status in {"incomplete", "unpaid"}:
        if at_period_end:
            raise BillingConflict(
                "An incomplete or unpaid subscription must be canceled immediately."
            )

        pending_invoices = await session.scalars(
            select(Invoice)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason.in_(
                    ("subscription_start", "subscription_renewal")
                ),
                Invoice.status == "open",
            )
            .with_for_update()
        )

        for pending_invoice in pending_invoices.all():
            pending_invoice.status = "void"

        previous_status = subscription.status
        subscription.cancel_at_period_end = False
        subscription.canceled_at = current_time
        subscription.ended_at = current_time
        subscription.status = "canceled"

        record_audit_event(
            session,
            action=(
                "billing.subscription.incomplete_canceled"
                if previous_status == "incomplete"
                else "billing.subscription.unpaid_canceled"
            ),
            actor_user_id=user_id,
            organization_id=organization_id,
            resource_type="organization_subscription",
            resource_id=str(subscription.id),
            details={"previous_status": previous_status},
        )

        await session.flush()
        return subscription

    period_end = normalize_utc(subscription.current_period_end)

    if at_period_end and period_end <= current_time:
        raise BillingConflict(
            "The current billing period has ended. "
            "Use immediate cancellation instead."
        )

    subscription.canceled_at = current_time

    if at_period_end:
        subscription.cancel_at_period_end = True
    else:
        pending_invoices = await session.scalars(
            select(Invoice)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason.in_(
                    ("subscription_start", "subscription_renewal")
                ),
                Invoice.status == "open",
            )
            .with_for_update()
        )

        for pending_invoice in pending_invoices.all():
            pending_invoice.status = "void"

        subscription.cancel_at_period_end = False
        subscription.status = "canceled"
        subscription.ended_at = current_time

    record_audit_event(
        session,
        action=(
            "billing.subscription.cancel_scheduled"
            if at_period_end
            else "billing.subscription.canceled"
        ),
        actor_user_id=user_id,
        organization_id=organization_id,
        resource_type="organization_subscription",
        resource_id=str(subscription.id),
        details={"at_period_end": at_period_end},
    )

    await session.flush()
    return subscription


async def reactivate_subscription(
    session: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    now: datetime | None = None,
) -> OrganizationSubscription:
    """Undo a scheduled cancellation before the current period ends."""

    subscription = await get_current_subscription(
        session,
        organization_id,
        lock=True,
    )

    if subscription is None or not subscription.cancel_at_period_end:
        raise BillingConflict(
            "There is no scheduled cancellation to reactivate."
        )

    current_time = normalize_utc(now or datetime.now(UTC))

    if normalize_utc(subscription.current_period_end) <= current_time:
        raise BillingConflict(
            "The billing period has ended; this subscription cannot "
            "be reactivated."
        )

    subscription.cancel_at_period_end = False
    subscription.canceled_at = None

    record_audit_event(
        session,
        action="billing.subscription.reactivated",
        actor_user_id=user_id,
        organization_id=organization_id,
        resource_type="organization_subscription",
        resource_id=str(subscription.id),
    )

    await session.flush()
    return subscription


async def create_invoice(
    session: AsyncSession,
    *,
    organization_id: UUID,
    currency: str,
    line_items: list[InvoiceLineItemCreate],
    tax_minor: int = 0,
    subscription_id: UUID | None = None,
    service_period_start: datetime | None = None,
    service_period_end: datetime | None = None,
    due_at: datetime | None = None,
    actor_user_id: UUID | None = None,
    notes: str | None = None,
    billing_reason: str = "manual",
    idempotency_key: str | None = None,
) -> Invoice:
    """Create an issued invoice with immutable line-item amounts."""

    normalized_currency = currency.strip().upper()

    if len(normalized_currency) != 3 or not normalized_currency.isalpha():
        raise BillingConflict("A valid three-letter currency is required.")

    if billing_reason not in {
        "manual",
        "subscription_start",
        "subscription_renewal",
    }:
        raise BillingConflict("Unsupported invoice billing reason.")

    if idempotency_key is not None:
        if not idempotency_key.strip() or len(idempotency_key) > 160:
            raise BillingConflict("Invalid invoice idempotency key.")

    if not line_items:
        raise BillingConflict("An invoice must contain at least one line.")

    if tax_minor < 0:
        raise BillingConflict("Tax cannot be negative.")

    if (
        (service_period_start is None) != (service_period_end is None)
        or (
            service_period_start is not None
            and service_period_end is not None
            and normalize_utc(service_period_end)
            <= normalize_utc(service_period_start)
        )
    ):
        raise BillingConflict("The invoice service period is invalid.")

    if subscription_id is not None:
        subscription = await session.scalar(
            select(OrganizationSubscription).where(
                OrganizationSubscription.id == subscription_id,
                OrganizationSubscription.organization_id == organization_id,
            )
        )

        if subscription is None:
            raise BillingConflict(
                "The subscription does not belong to this organization."
            )

        if subscription.currency != normalized_currency:
            raise BillingConflict(
                "Invoice currency does not match the subscription."
            )

    subtotal_minor = sum(
        item.quantity * item.unit_amount_minor
        for item in line_items
    )
    total_minor = subtotal_minor + tax_minor

    if idempotency_key is not None:
        existing = await session.scalar(
            select(Invoice)
            .options(selectinload(Invoice.line_items))
            .where(Invoice.idempotency_key == idempotency_key)
        )

        if existing is not None:
            if (
                existing.organization_id != organization_id
                or existing.subscription_id != subscription_id
                or existing.currency != normalized_currency
                or existing.total_minor != total_minor
                or existing.billing_reason != billing_reason
            ):
                raise BillingConflict(
                    "The invoice idempotency key was reused "
                    "with different invoice data."
                )
            return existing

    issued_at = datetime.now(UTC)

    invoice = Invoice(
        invoice_number=(
            f"INV-{issued_at:%Y%m}-{uuid4().hex[:12].upper()}"
        ),
        organization_id=organization_id,
        subscription_id=subscription_id,
        status="open",
        billing_reason=billing_reason,
        idempotency_key=idempotency_key,
        currency=normalized_currency,
        subtotal_minor=subtotal_minor,
        tax_minor=tax_minor,
        total_minor=total_minor,
        amount_paid_minor=0,
        service_period_start=service_period_start,
        service_period_end=service_period_end,
        issued_at=issued_at,
        due_at=due_at,
        notes=notes,
    )

    invoice.line_items.extend(
        InvoiceLineItem(
            description=item.description,
            item_type=item.item_type,
            quantity=item.quantity,
            unit_amount_minor=item.unit_amount_minor,
            total_amount_minor=item.quantity * item.unit_amount_minor,
            details_json=item.details_json,
        )
        for item in line_items
    )

    session.add(invoice)

    record_audit_event(
        session,
        action="billing.invoice.issued",
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        resource_type="invoice",
        details={
            "billing_reason": billing_reason,
            "currency": normalized_currency,
            "subtotal_minor": subtotal_minor,
            "tax_minor": tax_minor,
            "total_minor": total_minor,
        },
    )

    await session.flush()
    return invoice


async def record_payment(
    session: AsyncSession,
    *,
    organization_id: UUID,
    provider: str,
    idempotency_key: str,
    amount_minor: int,
    currency: str,
    status: str,
    invoice_id: UUID | None = None,
    provider_reference: str | None = None,
    details_json: dict[str, Any] | None = None,
    actor_user_id: UUID | None = None,
) -> PaymentRecord:
    """Record a trusted payment result and apply it to an invoice.

    Call only after a payment provider callback or server-side transaction
    has been verified. This function itself does not verify provider
    signatures or create checkout sessions.
    """

    normalized_currency = currency.strip().upper()
    normalized_provider = provider.strip().lower()

    if not normalized_provider or len(normalized_provider) > 40:
        raise PaymentConflict("A valid payment provider is required.")

    if not idempotency_key or len(idempotency_key) > 128:
        raise PaymentConflict("A valid payment idempotency key is required.")

    if amount_minor <= 0:
        raise PaymentConflict("Payment amount must be greater than zero.")

    if len(normalized_currency) != 3 or not normalized_currency.isalpha():
        raise PaymentConflict("A valid three-letter currency is required.")

    if status not in {"pending", "succeeded", "failed"}:
        raise PaymentConflict("Unsupported initial payment status.")

    existing_payment = await session.scalar(
        select(PaymentRecord)
        .where(
            PaymentRecord.organization_id == organization_id,
            PaymentRecord.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )

    if existing_payment is not None:
        if (
            existing_payment.provider != normalized_provider
            or existing_payment.invoice_id != invoice_id
            or existing_payment.amount_minor != amount_minor
            or existing_payment.currency != normalized_currency
        ):
            raise PaymentConflict(
                "The idempotency key was reused for a different payment."
            )

        if (
            existing_payment.provider_reference
            and provider_reference
            and existing_payment.provider_reference != provider_reference
        ):
            raise PaymentConflict(
                "The payment reference conflicts with the stored payment."
            )

        if existing_payment.status == "succeeded":
            return existing_payment

        if existing_payment.status not in {"pending", status}:
            raise PaymentConflict(
                "A completed payment attempt cannot change its result."
            )

        payment = existing_payment
        payment.status = status
        payment.provider_reference = (
            provider_reference or payment.provider_reference
        )
        payment.details_json = details_json or payment.details_json
    else:
        payment = PaymentRecord(
            organization_id=organization_id,
            invoice_id=invoice_id,
            provider=normalized_provider,
            provider_reference=provider_reference,
            idempotency_key=idempotency_key,
            amount_minor=amount_minor,
            currency=normalized_currency,
            status=status,
            details_json=details_json or {},
        )
        session.add(payment)

    invoice: Invoice | None = None

    if invoice_id is not None:
        invoice = await session.scalar(
            select(Invoice)
            .where(
                Invoice.id == invoice_id,
                Invoice.organization_id == organization_id,
            )
            .with_for_update()
        )

        if invoice is None:
            raise PaymentConflict("The invoice does not exist.")

        if invoice.currency != normalized_currency:
            raise PaymentConflict(
                "Payment currency does not match the invoice."
            )

        if invoice.status not in {"open", "paid"}:
            raise PaymentConflict(
                "This invoice cannot accept a payment in its current state."
            )

    now = datetime.now(UTC)

    if status == "succeeded" and invoice is not None:
        outstanding = invoice.total_minor - invoice.amount_paid_minor

        if amount_minor > outstanding:
            raise PaymentConflict(
                "The payment exceeds the outstanding invoice balance."
            )

        if amount_minor <= 0:
            raise PaymentConflict("The payment amount must be positive.")

        invoice.amount_paid_minor += amount_minor

        if invoice.amount_paid_minor == invoice.total_minor:
            invoice.status = "paid"
            invoice.paid_at = now

            if invoice.subscription_id is not None:
                subscription = await session.scalar(
                    select(OrganizationSubscription)
                    .where(
                        OrganizationSubscription.id == invoice.subscription_id,
                        OrganizationSubscription.organization_id
                        == organization_id,
                    )
                    .with_for_update()
                )

                if (
                    subscription is not None
                    and invoice.billing_reason
                    in {"subscription_start", "subscription_renewal"}
                    and subscription.status not in {"canceled", "expired"}
                ):
                    if (
                        invoice.service_period_start is not None
                        and invoice.service_period_end is not None
                    ):
                        subscription.current_period_start = (
                            invoice.service_period_start
                        )
                        subscription.current_period_end = (
                            invoice.service_period_end
                        )

                    subscription.status = "active"
                    subscription.grace_period_ends_at = None
                    subscription.cancel_at_period_end = False
                    subscription.canceled_at = None
                    subscription.ended_at = None

    if status in {"succeeded", "failed"}:
        payment.processed_at = now

    record_audit_event(
        session,
        action=f"billing.payment.{status}",
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        resource_type="payment",
        resource_id=str(payment.id),
        details={
            "provider": normalized_provider,
            "amount_minor": amount_minor,
            "currency": normalized_currency,
            "invoice_id": str(invoice_id) if invoice_id else None,
        },
    )

    try:
        await session.flush()
    except IntegrityError as exc:
        raise PaymentConflict(
            "The payment conflicts with an existing provider reference."
        ) from exc

    return payment
