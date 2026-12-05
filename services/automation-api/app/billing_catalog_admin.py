"""Safe CLI for seeding plans and publishing versioned prices.

No actual commercial prices are seeded. Add prices explicitly after
deciding the product's pricing. Amounts use minor currency units:
BDT 100.00 is 10000; USD 10.00 is 1000.
"""

import argparse
import asyncio
from typing import Any

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.modules.billing_models import (
    PlanEntitlement,
    PlanPrice,
    SubscriptionPlan,
)


DEFAULT_PLANS: dict[str, dict[str, Any]] = {
    "starter": {
        "name": "Starter",
        "description": "Core AI support for small teams.",
        "trial_days": 14,
        "sort_order": 10,
        "entitlements": {
            "monthly_conversations": 1000,
            "monthly_ai_messages": 3000,
            "monthly_automation_runs": 250,
            "team_members": 3,
            "integrations": 2,
            "ai_customer_support": True,
            "knowledge_assistant": True,
            "custom_agents": False,
            "advanced_analytics": False,
        },
    },
    "growth": {
        "name": "Growth",
        "description": "Expanded support and workflow automation.",
        "trial_days": 14,
        "sort_order": 20,
        "entitlements": {
            "monthly_conversations": 5000,
            "monthly_ai_messages": 15000,
            "monthly_automation_runs": 2000,
            "team_members": 10,
            "integrations": 5,
            "ai_customer_support": True,
            "knowledge_assistant": True,
            "custom_agents": True,
            "advanced_analytics": True,
        },
    },
    "scale": {
        "name": "Scale",
        "description": "Higher-volume automation for growing teams.",
        "trial_days": 14,
        "sort_order": 30,
        "entitlements": {
            "monthly_conversations": 25000,
            "monthly_ai_messages": 75000,
            "monthly_automation_runs": 10000,
            "team_members": 25,
            "integrations": 15,
            "ai_customer_support": True,
            "knowledge_assistant": True,
            "custom_agents": True,
            "advanced_analytics": True,
            "priority_support": True,
        },
    },
    "enterprise": {
        "name": "Enterprise",
        "description": "Custom platform capacity and enterprise controls.",
        "trial_days": 0,
        "sort_order": 40,
        "entitlements": {
            "monthly_conversations": None,
            "monthly_ai_messages": None,
            "monthly_automation_runs": None,
            "team_members": None,
            "integrations": None,
            "ai_customer_support": True,
            "knowledge_assistant": True,
            "custom_agents": True,
            "advanced_analytics": True,
            "priority_support": True,
        },
    },
}


async def seed_default_plans() -> None:
    async with SessionLocal() as session:
        for code, definition in DEFAULT_PLANS.items():
            plan = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == code
                )
            )

            if plan is None:
                plan = SubscriptionPlan(
                    code=code,
                    name=definition["name"],
                    description=definition["description"],
                    trial_days=definition["trial_days"],
                    sort_order=definition["sort_order"],
                    is_active=True,
                    is_public=False,
                )
                session.add(plan)
                await session.flush()

            existing_keys = set(
                (
                    await session.scalars(
                        select(PlanEntitlement.entitlement_key).where(
                            PlanEntitlement.plan_id == plan.id
                        )
                    )
                ).all()
            )

            for key, value in definition["entitlements"].items():
                if key not in existing_keys:
                    session.add(
                        PlanEntitlement(
                            plan_id=plan.id,
                            entitlement_key=key,
                            value_json=value,
                            description=f"Plan entitlement: {key}",
                        )
                    )

        await session.commit()

    print(
        "Default plan definitions seeded as private plans. "
        "No prices were created or published."
    )


async def set_plan_price(
    *,
    plan_code: str,
    currency: str,
    billing_interval: str,
    amount_minor: int,
    publish: bool,
) -> None:
    normalized_currency = currency.strip().upper()

    if len(normalized_currency) != 3 or not normalized_currency.isalpha():
        raise SystemExit("Currency must contain three letters.")
    if amount_minor < 0:
        raise SystemExit("Price cannot be negative.")

    async with SessionLocal() as session:
        plan = await session.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.code == plan_code)
            .with_for_update()
        )

        if plan is None:
            raise SystemExit(f"Plan '{plan_code}' does not exist.")

        prices = await session.scalars(
            select(PlanPrice)
            .where(
                PlanPrice.plan_id == plan.id,
                PlanPrice.currency == normalized_currency,
                PlanPrice.billing_interval == billing_interval,
            )
            .with_for_update()
        )

        existing_prices = prices.all()
        for price in existing_prices:
            price.is_active = False

        latest_version = await session.scalar(
            select(func.max(PlanPrice.version)).where(
                PlanPrice.plan_id == plan.id,
                PlanPrice.currency == normalized_currency,
                PlanPrice.billing_interval == billing_interval,
            )
        )

        price = PlanPrice(
            plan_id=plan.id,
            currency=normalized_currency,
            billing_interval=billing_interval,
            unit_amount_minor=amount_minor,
            version=int(latest_version or 0) + 1,
            is_active=True,
        )
        session.add(price)

        if publish:
            plan.is_active = True
            plan.is_public = True

        await session.commit()

    print(
        f"Published price version {price.version} for {plan_code}: "
        f"{normalized_currency} {amount_minor} minor units "
        f"({billing_interval})."
    )


async def publish_plan(plan_code: str, publish: bool) -> None:
    async with SessionLocal() as session:
        plan = await session.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.code == plan_code)
            .with_for_update()
        )

        if plan is None:
            raise SystemExit(f"Plan '{plan_code}' does not exist.")

        if publish:
            active_price = await session.scalar(
                select(PlanPrice.id)
                .where(
                    PlanPrice.plan_id == plan.id,
                    PlanPrice.is_active.is_(True),
                )
                .limit(1)
            )
            if active_price is None:
                raise SystemExit(
                    "A plan must have an active price before publication."
                )

        plan.is_public = publish
        plan.is_active = True if publish else plan.is_active
        await session.commit()

    print(f"Plan '{plan_code}' public={publish}.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage the private subscription plan catalog."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser(
        "seed-defaults",
        help="Create starter/growth/scale/enterprise definitions.",
    )

    price_parser = commands.add_parser(
        "set-price",
        help="Create a new immutable active price version.",
    )
    price_parser.add_argument("--plan-code", required=True)
    price_parser.add_argument("--currency", required=True)
    price_parser.add_argument(
        "--billing-interval",
        choices=("monthly", "yearly"),
        required=True,
    )
    price_parser.add_argument("--amount-minor", type=int, required=True)
    price_parser.add_argument(
        "--publish",
        action="store_true",
        help="Also make the plan visible in the public catalog.",
    )

    publish_parser = commands.add_parser("publish")
    publish_parser.add_argument("--plan-code", required=True)

    hide_parser = commands.add_parser("unpublish")
    hide_parser.add_argument("--plan-code", required=True)

    return parser


async def async_main(args: argparse.Namespace) -> None:
    if args.command == "seed-defaults":
        await seed_default_plans()
    elif args.command == "set-price":
        await set_plan_price(
            plan_code=args.plan_code,
            currency=args.currency,
            billing_interval=args.billing_interval,
            amount_minor=args.amount_minor,
            publish=args.publish,
        )
    elif args.command == "publish":
        await publish_plan(args.plan_code, True)
    elif args.command == "unpublish":
        await publish_plan(args.plan_code, False)


def main() -> None:
    args = build_parser().parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
