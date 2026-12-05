
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.modules.billing_models import (
    PlanEntitlement,
    PlanPrice,
    SubscriptionPlan,
)


@pytest.mark.asyncio
async def test_plan_catalog_persists_prices_and_entitlements(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        plan = SubscriptionPlan(
            code="growth",
            name="Growth",
            description="Growth plan for expanding organizations.",
            is_active=True,
            is_public=True,
            trial_days=14,
            sort_order=20,
        )

        plan.prices.append(
            PlanPrice(
                currency="BDT",
                billing_interval="monthly",
                unit_amount_minor=299000,
                version=1,
                is_active=True,
            )
        )

        plan.entitlements.extend(
            [
                PlanEntitlement(
                    entitlement_key="monthly_conversations",
                    value_json=2000,
                ),
                PlanEntitlement(
                    entitlement_key="ai_customer_support",
                    value_json=True,
                ),
                PlanEntitlement(
                    entitlement_key="team_members",
                    value_json=5,
                ),
            ]
        )

        session.add(plan)
        await session.commit()
        plan_code = plan.code

    async with test_session_factory() as session:
        saved_plan = await session.scalar(
            select(SubscriptionPlan)
            .options(
                selectinload(SubscriptionPlan.prices),
                selectinload(SubscriptionPlan.entitlements),
            )
            .where(SubscriptionPlan.code == plan_code)
        )

        assert saved_plan is not None
        assert saved_plan.is_public is True
        assert saved_plan.trial_days == 14

        assert len(saved_plan.prices) == 1
        assert saved_plan.prices[0].currency == "BDT"
        assert saved_plan.prices[0].unit_amount_minor == 299000

        entitlements = {
            item.entitlement_key: item.value_json
            for item in saved_plan.entitlements
        }

        assert entitlements["monthly_conversations"] == 2000
        assert entitlements["ai_customer_support"] is True
        assert entitlements["team_members"] == 5


@pytest.mark.asyncio
async def test_plan_price_allows_only_one_active_price_per_currency_interval(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        plan = SubscriptionPlan(
            code="starter",
            name="Starter",
        )

        plan.prices.extend(
            [
                PlanPrice(
                    currency="USD",
                    billing_interval="monthly",
                    unit_amount_minor=0,
                    version=1,
                    is_active=False,
                ),
                PlanPrice(
                    currency="USD",
                    billing_interval="monthly",
                    unit_amount_minor=0,
                    version=2,
                    is_active=True,
                ),
            ]
        )

        session.add(plan)
        await session.commit()

        duplicate_active_price = PlanPrice(
            plan_id=plan.id,
            currency="USD",
            billing_interval="monthly",
            unit_amount_minor=1000,
            version=3,
            is_active=True,
        )

        session.add(duplicate_active_price)

        with pytest.raises(IntegrityError):
            await session.commit()

        await session.rollback()
