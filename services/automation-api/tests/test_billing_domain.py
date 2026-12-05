from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.billing_maintenance import process_subscription_lifecycle
from app.modules.billing_models import (
    Invoice,
    OrganizationSubscription,
    PlanEntitlement,
    PlanPrice,
    SubscriptionPlan,
    UsageCounter,
)
from app.modules.billing_schemas import InvoiceLineItemCreate
from app.modules.billing_service import (
    BillingConflict,
    cancel_subscription,
    create_invoice,
    create_trial_subscription,
    reactivate_subscription,
    record_payment,
)
from app.modules.identity_models import User
from app.modules.models import Organization
from app.modules.usage_service import (
    UsageLimitExceeded,
    record_usage,
)


async def create_trial_fixture(
    session: AsyncSession,
    *,
    slug: str,
    now: datetime | None = None,
) -> tuple[Organization, User, SubscriptionPlan, OrganizationSubscription]:
    organization = Organization(
        name=f"Organization {slug}",
        slug=slug,
    )
    user = User(
        email=f"{slug}@example.test",
        display_name="Billing Owner",
        password_hash="test-password-hash",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    plan = SubscriptionPlan(
        code=f"starter-{slug}",
        name="Starter",
        description="Test plan",
        is_active=True,
        is_public=True,
        trial_days=14,
        sort_order=10,
    )
    plan.prices.append(
        PlanPrice(
            currency="USD",
            billing_interval="monthly",
            unit_amount_minor=2500,
            version=1,
            is_active=True,
        )
    )
    plan.entitlements.extend(
        [
            PlanEntitlement(
                entitlement_key="monthly_ai_messages",
                value_json=10,
            ),
            PlanEntitlement(
                entitlement_key="monthly_conversations",
                value_json=100,
            ),
            PlanEntitlement(
                entitlement_key="ai_customer_support",
                value_json=True,
            ),
            PlanEntitlement(
                entitlement_key="custom_agents",
                value_json=False,
            ),
        ]
    )

    session.add_all([organization, user, plan])
    await session.flush()

    subscription = await create_trial_subscription(
        session,
        organization_id=organization.id,
        user_id=user.id,
        plan_code=plan.code,
        currency="USD",
        billing_interval="monthly",
        now=now,
    )
    await session.flush()

    return organization, user, plan, subscription


@pytest.mark.asyncio
async def test_trial_snapshots_plan_entitlements_and_price(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, _, plan, subscription = await create_trial_fixture(
            session,
            slug="trial-snapshot",
        )
        await session.commit()

        assert subscription.status == "trialing"
        assert subscription.plan_code_snapshot == "starter-trial-snapshot"
        assert subscription.currency == "USD"
        assert subscription.unit_amount_minor == 2500
        assert subscription.price_version == 1
        assert subscription.entitlements_snapshot[
            "monthly_ai_messages"
        ] == 10

        entitlement = await session.scalar(
            select(PlanEntitlement).where(
                PlanEntitlement.plan_id == plan.id,
                PlanEntitlement.entitlement_key == "monthly_ai_messages",
            )
        )
        assert entitlement is not None
        entitlement.value_json = 999
        await session.commit()

        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )
        assert saved_subscription is not None
        assert saved_subscription.entitlements_snapshot[
            "monthly_ai_messages"
        ] == 10
        assert saved_subscription.organization_id == organization.id


@pytest.mark.asyncio
async def test_organization_cannot_start_a_second_trial(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user, _, _ = await create_trial_fixture(
            session,
            slug="single-trial",
        )
        await session.commit()

        with pytest.raises(BillingConflict):
            await create_trial_subscription(
                session,
                organization_id=organization.id,
                user_id=user.id,
                plan_code="starter",
                currency="USD",
                billing_interval="monthly",
            )


@pytest.mark.asyncio
async def test_scheduled_cancellation_can_be_reactivated(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user, _, subscription = await create_trial_fixture(
            session,
            slug="cancel-reactivate",
        )
        await session.commit()

        canceled = await cancel_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            at_period_end=True,
        )
        assert canceled.cancel_at_period_end is True
        assert canceled.status == "trialing"
        await session.commit()

        reactivated = await reactivate_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
        )
        assert reactivated.cancel_at_period_end is False
        assert reactivated.canceled_at is None
        assert reactivated.status == "trialing"
        assert reactivated.id == subscription.id


@pytest.mark.asyncio
async def test_manual_invoice_payment_does_not_change_subscription_status(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user, _, subscription = await create_trial_fixture(
            session,
            slug="invoice-payment",
        )
        now = datetime.now(UTC)

        invoice = await create_invoice(
            session,
            organization_id=organization.id,
            subscription_id=subscription.id,
            currency="USD",
            service_period_start=now,
            service_period_end=now + timedelta(days=30),
            actor_user_id=user.id,
            line_items=[
                InvoiceLineItemCreate(
                    description="Monthly subscription",
                    item_type="subscription",
                    quantity=1,
                    unit_amount_minor=2500,
                )
            ],
        )
        await session.commit()

        payment = await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=invoice.id,
            provider="test-provider",
            provider_reference="test-payment-001",
            idempotency_key="payment-request-001",
            amount_minor=2500,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )
        payment_id = payment.id
        await session.commit()

        duplicate = await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=invoice.id,
            provider="test-provider",
            provider_reference="test-payment-001",
            idempotency_key="payment-request-001",
            amount_minor=2500,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )
        assert duplicate.id == payment_id
        await session.commit()

        saved_invoice = await session.get(Invoice, invoice.id)
        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )

        assert saved_invoice is not None
        assert saved_invoice.status == "paid"
        assert saved_invoice.amount_paid_minor == 2500
        assert saved_subscription is not None
        # Manual invoice payments must not activate a subscription.
        assert saved_subscription.status == "trialing"


@pytest.mark.asyncio
async def test_usage_is_idempotent_and_enforces_quota(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, _, _, subscription = await create_trial_fixture(
            session,
            slug="usage-quota",
        )

        # Save scalar IDs before rollback, because SQLAlchemy expires
        # ORM instances after a transaction rollback.
        organization_id = organization.id
        subscription_id = subscription.id

        await session.commit()

        first = await record_usage(
            session,
            organization_id=organization.id,
            entitlement_key="monthly_ai_messages",
            quantity=6,
            idempotency_key="ai-request-001",
            source="ai_customer_support",
        )
        assert first.duplicate is False
        assert first.current_usage == 6
        assert first.limit == 10
        await session.commit()

        duplicate = await record_usage(
            session,
            organization_id=organization.id,
            entitlement_key="monthly_ai_messages",
            quantity=6,
            idempotency_key="ai-request-001",
            source="ai_customer_support",
        )
        assert duplicate.duplicate is True
        assert duplicate.event_id == first.event_id
        assert duplicate.current_usage == 6
        await session.commit()

        with pytest.raises(UsageLimitExceeded):
            await record_usage(
                session,
                organization_id=organization.id,
                entitlement_key="monthly_ai_messages",
                quantity=5,
                idempotency_key="ai-request-002",
                source="ai_customer_support",
            )

        # A rejected event and its attempted counter change must not persist.
        await session.rollback()

        counter = await session.scalar(
            select(UsageCounter).where(
                UsageCounter.organization_id == organization_id,
                UsageCounter.subscription_id == subscription_id,
                UsageCounter.entitlement_key == "monthly_ai_messages",
            )
        )
        assert counter is not None
        assert counter.quantity == 6


@pytest.mark.asyncio
async def test_subscription_lifecycle_expires_trials_and_marks_past_due(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)

    async with test_session_factory() as session:
        expired_org, _, _, expired_trial = await create_trial_fixture(
            session,
            slug="expired-trial",
            now=now - timedelta(days=30),
        )

        past_due_org, _, _, past_due_subscription = await create_trial_fixture(
            session,
            slug="past-due",
            now=now - timedelta(days=30),
        )
        past_due_subscription.status = "active"
        past_due_subscription.trial_started_at = None
        past_due_subscription.trial_ends_at = None
        past_due_subscription.current_period_start = now - timedelta(days=45)
        past_due_subscription.current_period_end = now - timedelta(days=1)

        await session.commit()

        first_run = await process_subscription_lifecycle(
            session,
            now=now,
        )

        assert first_run["trials_expired"] == 1
        assert first_run["subscriptions_past_due"] == 1

        saved_trial = await session.get(
            OrganizationSubscription,
            expired_trial.id,
        )
        saved_active = await session.get(
            OrganizationSubscription,
            past_due_subscription.id,
        )
        assert saved_trial is not None
        assert saved_trial.status == "expired"
        assert saved_active is not None
        assert saved_active.status == "past_due"
        assert saved_active.grace_period_ends_at is not None

        second_run = await process_subscription_lifecycle(
            session,
            now=now + timedelta(days=8),
        )
        assert second_run["subscriptions_unpaid"] == 1

        saved_active = await session.get(
            OrganizationSubscription,
            past_due_subscription.id,
        )
        assert saved_active is not None
        assert saved_active.status == "unpaid"
        assert expired_org.id != past_due_org.id
