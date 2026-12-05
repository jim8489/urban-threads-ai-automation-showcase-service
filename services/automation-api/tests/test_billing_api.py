import asyncio

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import app
from app.modules.billing_models import PlanPrice, SubscriptionPlan


def test_public_catalog_only_returns_public_priced_plans(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async def prepare() -> None:
        async with test_session_factory() as session:
            public_plan = SubscriptionPlan(
                code="api-public",
                name="Public plan",
                is_active=True,
                is_public=True,
                trial_days=7,
                sort_order=1,
            )
            public_plan.prices.append(
                PlanPrice(
                    currency="USD",
                    billing_interval="monthly",
                    unit_amount_minor=1200,
                    version=1,
                    is_active=True,
                )
            )

            private_plan = SubscriptionPlan(
                code="api-private",
                name="Private plan",
                is_active=True,
                is_public=False,
                trial_days=7,
                sort_order=2,
            )
            unpriced_plan = SubscriptionPlan(
                code="api-unpriced",
                name="Unpriced plan",
                is_active=True,
                is_public=True,
                trial_days=7,
                sort_order=3,
            )

            session.add_all([public_plan, private_plan, unpriced_plan])
            await session.commit()

    asyncio.run(prepare())

    with TestClient(app) as client:
        response = client.get("/api/v1/billing/plans")

    assert response.status_code == 200
    plans = response.json()
    assert [plan["code"] for plan in plans] == ["api-public"]
    assert plans[0]["prices"][0]["currency"] == "USD"


def test_organization_billing_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/organizations/"
            "00000000-0000-0000-0000-000000000001/subscription"
        )

    assert response.status_code == 401


def test_paid_subscription_purchase_requires_authentication() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/organizations/"
            "00000000-0000-0000-0000-000000000001/"
            "subscriptions/purchase",
            json={
                "plan_code": "starter",
                "currency": "USD",
                "billing_interval": "monthly",
            },
        )

    assert response.status_code == 401
