"""Subscription entitlement checks and monthly usage metering."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing_models import (
    OrganizationSubscription,
    UsageCounter,
    UsageEvent,
)
from app.modules.billing_service import (
    add_calendar_months,
    get_current_subscription,
    normalize_utc,
)


class SubscriptionAccessRequired(Exception):
    """The organization has no subscription with usable access."""


class FeatureNotIncluded(Exception):
    """The plan does not grant the requested feature or resource."""


class UsageLimitExceeded(Exception):
    """The requested usage would exceed the current plan quota."""


class UsageIdempotencyConflict(Exception):
    """A usage idempotency key was reused for a different event."""


@dataclass(frozen=True, slots=True)
class UsageRecordResult:
    event_id: UUID
    entitlement_key: str
    quantity: int
    current_usage: int
    limit: int | None
    period_start: datetime
    period_end: datetime
    duplicate: bool


def _subscription_allows_usage(
    subscription: OrganizationSubscription,
    now: datetime,
) -> bool:
    period_start = normalize_utc(subscription.current_period_start)
    period_end = normalize_utc(subscription.current_period_end)

    if subscription.status in {"active", "trialing"}:
        return period_start <= now < period_end

    if subscription.status == "past_due":
        grace_end = subscription.grace_period_ends_at
        return (
            grace_end is not None
            and period_start <= now
            and now < normalize_utc(grace_end)
        )

    return False


def get_monthly_usage_period(
    subscription: OrganizationSubscription,
    now: datetime,
) -> tuple[datetime, datetime]:
    """Return the current monthly usage window inside a billing period.

    Usage windows are anchored to the subscription period start, not to
    the calendar month. During a past-due grace period, additional usage
    remains assigned to the final month of the expired paid period.
    """

    current_time = normalize_utc(now)
    billing_start = normalize_utc(subscription.current_period_start)
    billing_end = normalize_utc(subscription.current_period_end)

    if not _subscription_allows_usage(subscription, current_time):
        raise SubscriptionAccessRequired(
            "The subscription is not currently entitled to use this service."
        )

    if subscription.status == "past_due":
        # Do not silently grant a new month's quota before renewal payment.
        probe = billing_end - timedelta(microseconds=1)
    else:
        probe = current_time

    if probe < billing_start:
        raise SubscriptionAccessRequired(
            "The subscription billing period has not started."
        )

    month_offset = (
        (probe.year - billing_start.year) * 12
        + (probe.month - billing_start.month)
    )
    month_offset = max(0, month_offset)

    candidate_start = add_calendar_months(
        billing_start,
        month_offset,
    )

    if candidate_start > probe:
        month_offset -= 1

    if month_offset < 0:
        raise SubscriptionAccessRequired(
            "The monthly usage period cannot be determined."
        )

    period_start = add_calendar_months(
        billing_start,
        month_offset,
    )
    period_end = min(
        add_calendar_months(billing_start, month_offset + 1),
        billing_end,
    )

    if not period_start <= probe < period_end:
        raise SubscriptionAccessRequired(
            "The monthly usage period is outside the subscription period."
        )

    return period_start, period_end


async def get_usable_subscription(
    session: AsyncSession,
    organization_id: UUID,
    *,
    now: datetime | None = None,
) -> OrganizationSubscription:
    current_time = normalize_utc(now or datetime.now(UTC))

    subscription = await get_current_subscription(
        session,
        organization_id,
    )

    if subscription is None or not _subscription_allows_usage(
        subscription,
        current_time,
    ):
        raise SubscriptionAccessRequired(
            "An active subscription is required to use this service."
        )

    return subscription


async def assert_feature_enabled(
    session: AsyncSession,
    *,
    organization_id: UUID,
    entitlement_key: str,
    now: datetime | None = None,
) -> OrganizationSubscription:
    """Enforce a boolean plan feature before executing an action."""

    subscription = await get_usable_subscription(
        session,
        organization_id,
        now=now,
    )

    value = subscription.entitlements_snapshot.get(entitlement_key)

    if value is not True:
        raise FeatureNotIncluded(
            f"The current plan does not include '{entitlement_key}'."
        )

    return subscription


async def assert_resource_limit(
    session: AsyncSession,
    *,
    organization_id: UUID,
    entitlement_key: str,
    current_count: int,
    additional: int = 1,
) -> OrganizationSubscription:
    """Check a non-periodic resource count such as seats or integrations.

    A null entitlement represents unlimited capacity.
    """

    if current_count < 0 or additional < 0:
        raise ValueError("Resource counts cannot be negative.")

    subscription = await get_usable_subscription(
        session,
        organization_id,
    )

    values = subscription.entitlements_snapshot

    if entitlement_key not in values:
        raise FeatureNotIncluded(
            f"The current plan does not include '{entitlement_key}'."
        )

    limit = values[entitlement_key]

    if limit is None:
        return subscription

    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError(
            "Resource entitlements must be a non-negative integer or null."
        )

    if current_count + additional > limit:
        raise UsageLimitExceeded(
            f"The '{entitlement_key}' resource limit has been reached."
        )

    return subscription


async def record_usage(
    session: AsyncSession,
    *,
    organization_id: UUID,
    entitlement_key: str,
    quantity: int,
    idempotency_key: str,
    source: str,
    external_reference: str | None = None,
    now: datetime | None = None,
) -> UsageRecordResult:
    """Atomically record metered usage and enforce the current monthly quota.

    The usage event and counter update share the caller's transaction.
    If a quota is exceeded, the attempted event is removed before raising.
    """

    if quantity <= 0:
        raise ValueError("Usage quantity must be greater than zero.")

    if not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("A valid usage idempotency key is required.")

    if not source or len(source) > 60:
        raise ValueError("A valid usage source is required.")

    current_time = normalize_utc(now or datetime.now(UTC))

    subscription = await get_usable_subscription(
        session,
        organization_id,
        now=current_time,
    )

    values = subscription.entitlements_snapshot

    if entitlement_key not in values:
        raise FeatureNotIncluded(
            f"The current plan does not include '{entitlement_key}'."
        )

    limit = values[entitlement_key]

    if isinstance(limit, bool) or (
        limit is not None and (not isinstance(limit, int) or limit < 0)
    ):
        raise ValueError(
            "Usage entitlements must be a non-negative integer or null."
        )

    if limit is not None and quantity > limit:
        raise UsageLimitExceeded(
            f"The requested usage exceeds the '{entitlement_key}' quota."
        )

    period_start, period_end = get_monthly_usage_period(
        subscription,
        current_time,
    )

    existing_event = await session.scalar(
        select(UsageEvent).where(
            UsageEvent.organization_id == organization_id,
            UsageEvent.idempotency_key == idempotency_key,
        )
    )

    if existing_event is not None:
        if (
            existing_event.entitlement_key != entitlement_key
            or existing_event.quantity != quantity
            or existing_event.source != source
            or existing_event.subscription_id != subscription.id
            or existing_event.external_reference != external_reference
        ):
            raise UsageIdempotencyConflict(
                "This idempotency key was already used for another usage event."
            )

        counter = await session.scalar(
            select(UsageCounter).where(
                UsageCounter.organization_id == organization_id,
                UsageCounter.entitlement_key == entitlement_key,
                UsageCounter.period_start == existing_event.period_start,
            )
        )

        return UsageRecordResult(
            event_id=existing_event.id,
            entitlement_key=entitlement_key,
            quantity=quantity,
            current_usage=counter.quantity if counter is not None else quantity,
            limit=counter.limit_snapshot if counter is not None else limit,
            period_start=existing_event.period_start,
            period_end=existing_event.period_end,
            duplicate=True,
        )

    dialect_name = session.get_bind().dialect.name

    insert_statement: Any
    if dialect_name == "postgresql":
        insert_statement = pg_insert
    elif dialect_name == "sqlite":
        insert_statement = sqlite_insert
    else:
        raise RuntimeError(
            f"Usage metering does not support database dialect "
            f"'{dialect_name}'."
        )

    event_statement = (
        insert_statement(UsageEvent)
        .values(
            id=uuid4(),
            organization_id=organization_id,
            subscription_id=subscription.id,
            entitlement_key=entitlement_key,
            quantity=quantity,
            idempotency_key=idempotency_key,
            source=source,
            external_reference=external_reference,
            period_start=period_start,
            period_end=period_end,
            created_at=current_time,
        )
        .on_conflict_do_nothing(
            index_elements=[
                UsageEvent.organization_id,
                UsageEvent.idempotency_key,
            ]
        )
        .returning(UsageEvent.id)
    )

    event_id = await session.scalar(event_statement)

    if event_id is None:
        existing_event = await session.scalar(
            select(UsageEvent).where(
                UsageEvent.organization_id == organization_id,
                UsageEvent.idempotency_key == idempotency_key,
            )
        )

        if existing_event is None:
            raise RuntimeError(
                "Usage event conflict could not be resolved."
            )

        if (
            existing_event.entitlement_key != entitlement_key
            or existing_event.quantity != quantity
            or existing_event.source != source
            or existing_event.subscription_id != subscription.id
            or existing_event.external_reference != external_reference
        ):
            raise UsageIdempotencyConflict(
                "This idempotency key was already used for another usage event."
            )

        counter = await session.scalar(
            select(UsageCounter).where(
                UsageCounter.organization_id == organization_id,
                UsageCounter.entitlement_key == entitlement_key,
                UsageCounter.period_start == existing_event.period_start,
            )
        )

        return UsageRecordResult(
            event_id=existing_event.id,
            entitlement_key=entitlement_key,
            quantity=quantity,
            current_usage=counter.quantity if counter is not None else quantity,
            limit=counter.limit_snapshot if counter is not None else limit,
            period_start=existing_event.period_start,
            period_end=existing_event.period_end,
            duplicate=True,
        )

    counter_values = {
        "id": uuid4(),
        "organization_id": organization_id,
        "subscription_id": subscription.id,
        "entitlement_key": entitlement_key,
        "period_start": period_start,
        "period_end": period_end,
        "quantity": quantity,
        "limit_snapshot": limit,
        "updated_at": current_time,
    }

    counter_insert = insert_statement(UsageCounter).values(**counter_values)

    update_values = {
        "quantity": UsageCounter.quantity + quantity,
        "limit_snapshot": limit,
        "subscription_id": subscription.id,
        "period_end": period_end,
        "updated_at": current_time,
    }

    if limit is None:
        counter_statement = counter_insert.on_conflict_do_update(
            index_elements=[
                UsageCounter.organization_id,
                UsageCounter.entitlement_key,
                UsageCounter.period_start,
            ],
            set_=update_values,
        )
    else:
        counter_statement = counter_insert.on_conflict_do_update(
            index_elements=[
                UsageCounter.organization_id,
                UsageCounter.entitlement_key,
                UsageCounter.period_start,
            ],
            set_=update_values,
            where=(UsageCounter.quantity + quantity <= limit),
        )

    current_usage = await session.scalar(
        counter_statement.returning(UsageCounter.quantity)
    )

    if current_usage is None:
        await session.execute(
            delete(UsageEvent).where(UsageEvent.id == event_id)
        )
        raise UsageLimitExceeded(
            f"The '{entitlement_key}' quota has been reached."
        )

    return UsageRecordResult(
        event_id=event_id,
        entitlement_key=entitlement_key,
        quantity=quantity,
        current_usage=current_usage,
        limit=limit,
        period_start=period_start,
        period_end=period_end,
        duplicate=False,
    )
