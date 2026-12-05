from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.billing_maintenance import process_subscription_lifecycle
from app.modules.billing_models import (
    PaymentRecord,
    Invoice,
    OrganizationSubscription,
    PlanEntitlement,
    PlanPrice,
    SubscriptionPlan,
    UsageCounter,
)
from app.modules.billing_service import (
    create_paid_subscription,
    create_trial_subscription,
    record_payment,
    normalize_utc,
)
from app.modules.identity_models import User
from app.modules.models import Organization
from app.modules.usage_service import record_usage


async def create_test_organization_and_plan(
    session: AsyncSession,
    *,
    slug: str,
    trial_days: int = 14,
    monthly_price: int = 2500,
    yearly_price: int = 25000,
) -> tuple[Organization, User, SubscriptionPlan]:
    organization = Organization(
        name=f"Billing Test {slug}",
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
        code=f"plan-{slug}",
        name=f"Plan {slug}",
        description="Automated billing test plan.",
        is_active=True,
        is_public=True,
        trial_days=trial_days,
        sort_order=10,
    )

    plan.prices.extend(
        [
            PlanPrice(
                currency="USD",
                billing_interval="monthly",
                unit_amount_minor=monthly_price,
                version=1,
                is_active=True,
            ),
            PlanPrice(
                currency="USD",
                billing_interval="yearly",
                unit_amount_minor=yearly_price,
                version=1,
                is_active=True,
            ),
        ]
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
                entitlement_key="monthly_automation_runs",
                value_json=50,
            ),
            PlanEntitlement(
                entitlement_key="team_members",
                value_json=3,
            ),
            PlanEntitlement(
                entitlement_key="integrations",
                value_json=2,
            ),
            PlanEntitlement(
                entitlement_key="ai_customer_support",
                value_json=True,
            ),
        ]
    )

    session.add_all([organization, user, plan])
    await session.flush()

    return organization, user, plan


@pytest.mark.asyncio
async def test_yearly_subscription_usage_quota_resets_monthly(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Annual billing must not turn a monthly quota into an annual quota."""

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="annual-metering",
            )
        )

        subscription = await create_trial_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="yearly",
        )

        # Convert this fixture into an active annual subscription.
        anchor = datetime(2026, 1, 31, tzinfo=UTC)
        subscription.status = "active"
        subscription.billing_interval = "yearly"
        subscription.current_period_start = anchor
        subscription.current_period_end = datetime(
            2027, 1, 31, tzinfo=UTC
        )
        subscription.trial_started_at = None
        subscription.trial_ends_at = None
        await session.commit()

        february_usage = await record_usage(
            session,
            organization_id=organization.id,
            entitlement_key="monthly_ai_messages",
            quantity=10,
            idempotency_key="annual-february-usage",
            source="ai_customer_support",
            now=datetime(2026, 2, 15, tzinfo=UTC),
        )

        assert february_usage.period_start == datetime(
            2026, 1, 31, tzinfo=UTC
        )
        assert february_usage.period_end == datetime(
            2026, 2, 28, tzinfo=UTC
        )
        assert february_usage.current_usage == 10
        await session.commit()

        march_usage = await record_usage(
            session,
            organization_id=organization.id,
            entitlement_key="monthly_ai_messages",
            quantity=1,
            idempotency_key="annual-march-usage",
            source="ai_customer_support",
            now=datetime(2026, 3, 15, tzinfo=UTC),
        )

        assert march_usage.period_start == datetime(
            2026, 2, 28, tzinfo=UTC
        )
        assert march_usage.period_end == datetime(
            2026, 3, 31, tzinfo=UTC
        )
        assert march_usage.current_usage == 1
        await session.commit()

        counters = await session.scalars(
            select(UsageCounter)
            .where(
                UsageCounter.organization_id == organization.id,
                UsageCounter.entitlement_key == "monthly_ai_messages",
            )
            .order_by(UsageCounter.period_start)
        )

        saved_counters = counters.all()
        assert len(saved_counters) == 2
        assert [item.quantity for item in saved_counters] == [10, 1]


@pytest.mark.asyncio
async def test_paid_subscription_creates_initial_invoice_and_is_idempotent(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="paid-start",
                trial_days=0,
            )
        )

        subscription, invoice = await create_paid_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
        )

        assert subscription.status == "incomplete"
        assert subscription.plan_code_snapshot == plan.code
        assert invoice.status == "open"
        assert invoice.billing_reason == "subscription_start"
        assert invoice.total_minor == 2500
        assert invoice.amount_paid_minor == 0

        await session.commit()

        duplicate_subscription, duplicate_invoice = (
            await create_paid_subscription(
                session,
                organization_id=organization.id,
                user_id=user.id,
                plan_code=plan.code,
                currency="USD",
                billing_interval="monthly",
            )
        )

        assert duplicate_subscription.id == subscription.id
        assert duplicate_invoice.id == invoice.id


@pytest.mark.asyncio
async def test_renewal_invoice_is_created_once_and_payment_renews_subscription(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="renewal-flow",
            )
        )

        subscription = await create_trial_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
            now=now - timedelta(days=40),
        )

        previous_period_end = now - timedelta(days=1)

        subscription.status = "active"
        subscription.billing_interval = "monthly"
        subscription.current_period_start = (
            previous_period_end - timedelta(days=30)
        )
        subscription.current_period_end = previous_period_end
        subscription.trial_started_at = None
        subscription.trial_ends_at = None

        await session.commit()

        first_run = await process_subscription_lifecycle(
            session,
            now=now,
        )

        assert first_run["renewal_invoices_created"] == 1
        assert first_run["subscriptions_past_due"] == 1

        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )
        assert saved_subscription is not None
        assert saved_subscription.status == "past_due"

        renewal_invoice = await session.scalar(
            select(Invoice).where(
                Invoice.organization_id == organization.id,
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason == "subscription_renewal",
            )
        )

        assert renewal_invoice is not None
        assert renewal_invoice.status == "open"
        assert renewal_invoice.total_minor == 2500
        assert normalize_utc(renewal_invoice.service_period_start) == previous_period_end
        assert normalize_utc(renewal_invoice.service_period_end) == datetime(
            2026, 7, 14, 12, 0, tzinfo=UTC
        )

        second_run = await process_subscription_lifecycle(
            session,
            now=now + timedelta(hours=1),
        )

        assert second_run["renewal_invoices_created"] == 0

        invoice_count = await session.scalar(
            select(func.count(Invoice.id)).where(
                Invoice.organization_id == organization.id,
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason == "subscription_renewal",
            )
        )
        assert invoice_count == 1

        payment = await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=renewal_invoice.id,
            provider="test-provider",
            provider_reference="renewal-payment-001",
            idempotency_key="renewal-payment-key-001",
            amount_minor=2500,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )

        payment_id = payment.id
        await session.commit()

        duplicate_payment = await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=renewal_invoice.id,
            provider="test-provider",
            provider_reference="renewal-payment-001",
            idempotency_key="renewal-payment-key-001",
            amount_minor=2500,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )

        assert duplicate_payment.id == payment_id
        await session.commit()

        saved_invoice = await session.get(Invoice, renewal_invoice.id)
        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )

        assert saved_invoice is not None
        assert saved_invoice.status == "paid"
        assert saved_invoice.amount_paid_minor == 2500

        assert saved_subscription is not None
        assert saved_subscription.status == "active"
        assert normalize_utc(saved_subscription.current_period_start) == previous_period_end
        assert normalize_utc(saved_subscription.current_period_end) == datetime(
            2026, 7, 14, 12, 0, tzinfo=UTC
        )
        assert saved_subscription.grace_period_ends_at is None


@pytest.mark.asyncio
async def test_scheduled_cancellation_does_not_create_renewal_invoice(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 7, 15, tzinfo=UTC)

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="cancel-before-renewal",
            )
        )

        subscription = await create_trial_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
            now=now - timedelta(days=40),
        )

        subscription.status = "active"
        subscription.current_period_start = now - timedelta(days=31)
        subscription.current_period_end = now - timedelta(days=1)
        subscription.trial_started_at = None
        subscription.trial_ends_at = None
        subscription.cancel_at_period_end = True

        await session.commit()

        result = await process_subscription_lifecycle(
            session,
            now=now,
        )

        assert result["subscriptions_canceled"] == 1
        assert result["renewal_invoices_created"] == 0

        saved = await session.get(
            OrganizationSubscription,
            subscription.id,
        )
        assert saved is not None
        assert saved.status == "canceled"

        invoice_count = await session.scalar(
            select(func.count(Invoice.id)).where(
                Invoice.organization_id == organization.id,
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason == "subscription_renewal",
            )
        )
        assert invoice_count == 0


@pytest.mark.asyncio
async def test_feature_and_resource_entitlements_are_enforced(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.usage_service import (
        FeatureNotIncluded,
        UsageLimitExceeded,
        assert_feature_enabled,
        assert_resource_limit,
    )

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="entitlement-enforcement",
            )
        )

        subscription = await create_trial_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
        )
        await session.commit()

        enabled = await assert_feature_enabled(
            session,
            organization_id=organization.id,
            entitlement_key="ai_customer_support",
        )
        assert enabled.id == subscription.id

        with pytest.raises(FeatureNotIncluded):
            await assert_feature_enabled(
                session,
                organization_id=organization.id,
                entitlement_key="custom_agents",
            )

        with pytest.raises(UsageLimitExceeded):
            await assert_resource_limit(
                session,
                organization_id=organization.id,
                entitlement_key="team_members",
                current_count=3,
                additional=1,
            )

        allowed = await assert_resource_limit(
            session,
            organization_id=organization.id,
            entitlement_key="team_members",
            current_count=2,
            additional=1,
        )
        assert allowed.id == subscription.id


@pytest.mark.asyncio
async def test_payment_cannot_be_attached_to_another_organizations_invoice(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.billing_service import PaymentConflict

    async with test_session_factory() as session:
        first_org, first_user, first_plan = (
            await create_test_organization_and_plan(
                session,
                slug="invoice-owner",
                trial_days=0,
            )
        )

        second_org, second_user, _ = (
            await create_test_organization_and_plan(
                session,
                slug="different-invoice-owner",
                trial_days=0,
            )
        )

        second_organization_id = second_org.id
        second_user_id = second_user.id

        _, invoice = await create_paid_subscription(
            session,
            organization_id=first_org.id,
            user_id=first_user.id,
            plan_code=first_plan.code,
            currency="USD",
            billing_interval="monthly",
        )

        invoice_id = invoice.id
        await session.commit()

        with pytest.raises(PaymentConflict):
            await record_payment(
                session,
                organization_id=second_organization_id,
                invoice_id=invoice_id,
                provider="test-provider",
                provider_reference="cross-tenant-payment",
                idempotency_key="cross-tenant-payment-key",
                amount_minor=2500,
                currency="USD",
                status="succeeded",
                actor_user_id=second_user_id,
            )

        await session.rollback()

        # Verify that the rejected cross-tenant payment was not persisted.
        payment_count = await session.scalar(
            select(func.count(PaymentRecord.id)).where(
                PaymentRecord.organization_id == second_organization_id,
                PaymentRecord.idempotency_key == "cross-tenant-payment-key",
            )
        )

        assert payment_count == 0


@pytest.mark.asyncio
async def test_partial_payments_activate_subscription_only_when_invoice_is_paid(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="partial-payments",
                trial_days=0,
            )
        )

        subscription, invoice = await create_paid_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
        )
        await session.commit()

        await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=invoice.id,
            provider="test-provider",
            provider_reference="partial-payment-001",
            idempotency_key="partial-payment-key-001",
            amount_minor=1000,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )
        await session.commit()

        saved_invoice = await session.get(Invoice, invoice.id)
        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )

        assert saved_invoice is not None
        assert saved_invoice.status == "open"
        assert saved_invoice.amount_paid_minor == 1000

        assert saved_subscription is not None
        assert saved_subscription.status == "incomplete"

        await record_payment(
            session,
            organization_id=organization.id,
            invoice_id=invoice.id,
            provider="test-provider",
            provider_reference="partial-payment-002",
            idempotency_key="partial-payment-key-002",
            amount_minor=1500,
            currency="USD",
            status="succeeded",
            actor_user_id=user.id,
        )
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
        assert saved_subscription.status == "active"


@pytest.mark.asyncio
async def test_incomplete_subscription_can_be_canceled_and_invoice_voided(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.billing_service import cancel_subscription

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="abandoned-purchase",
                trial_days=0,
            )
        )

        subscription, invoice = await create_paid_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
        )
        await session.commit()

        canceled = await cancel_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            at_period_end=False,
        )
        await session.commit()

        saved_invoice = await session.get(Invoice, invoice.id)

        assert canceled.status == "canceled"
        assert canceled.ended_at is not None
        assert saved_invoice is not None
        assert saved_invoice.status == "void"
        assert subscription.id == canceled.id


@pytest.mark.asyncio
async def test_unpaid_subscription_can_be_canceled_before_new_purchase(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.billing_service import cancel_subscription

    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)

    async with test_session_factory() as session:
        organization, user, plan = (
            await create_test_organization_and_plan(
                session,
                slug="unpaid-replacement",
            )
        )

        subscription = await create_trial_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
            now=now - timedelta(days=40),
        )

        subscription.status = "active"
        subscription.current_period_start = now - timedelta(days=31)
        subscription.current_period_end = now - timedelta(days=1)
        subscription.trial_started_at = None
        subscription.trial_ends_at = None
        await session.commit()

        await process_subscription_lifecycle(
            session,
            now=now,
        )

        await process_subscription_lifecycle(
            session,
            now=now + timedelta(days=8),
        )

        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )
        assert saved_subscription is not None
        assert saved_subscription.status == "unpaid"

        renewal_invoice = await session.scalar(
            select(Invoice).where(
                Invoice.subscription_id == subscription.id,
                Invoice.billing_reason == "subscription_renewal",
            )
        )
        assert renewal_invoice is not None
        assert renewal_invoice.status == "open"

        await cancel_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            at_period_end=False,
            now=now + timedelta(days=8),
        )
        await session.commit()

        saved_subscription = await session.get(
            OrganizationSubscription,
            subscription.id,
        )
        saved_invoice = await session.get(
            Invoice,
            renewal_invoice.id,
        )

        assert saved_subscription is not None
        assert saved_subscription.status == "canceled"
        assert saved_invoice is not None
        assert saved_invoice.status == "void"

        replacement, replacement_invoice = await create_paid_subscription(
            session,
            organization_id=organization.id,
            user_id=user.id,
            plan_code=plan.code,
            currency="USD",
            billing_interval="monthly",
        )

        assert replacement.id != subscription.id
        assert replacement.status == "incomplete"
        assert replacement_invoice.status == "open"
