"""Scheduled subscription lifecycle processing.

Run periodically through a deployment scheduler. Do not create an
in-process background scheduler inside the FastAPI worker.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal
from app.modules.billing_models import OrganizationSubscription
from app.modules.billing_schemas import InvoiceLineItemCreate
from app.modules.billing_service import (
    add_billing_interval,
    create_invoice,
    normalize_utc,
)


PAST_DUE_GRACE_DAYS = 7


async def process_subscription_lifecycle(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Advance expired trials and paid subscriptions safely."""

    current_time = normalize_utc(now or datetime.now(UTC))

    result = await session.scalars(
        select(OrganizationSubscription)
        .where(
            OrganizationSubscription.status.in_(
                ("trialing", "active", "past_due")
            )
        )
        .order_by(OrganizationSubscription.current_period_end)
        .with_for_update(skip_locked=True)
    )

    counts = {
        "trials_expired": 0,
        "subscriptions_canceled": 0,
        "subscriptions_past_due": 0,
        "subscriptions_unpaid": 0,
        "renewal_invoices_created": 0,
        "free_renewals_completed": 0,
    }

    for subscription in result.all():
        period_end = normalize_utc(subscription.current_period_end)

        if subscription.status in {"trialing", "active"}:
            if period_end > current_time:
                continue

            if subscription.cancel_at_period_end:
                subscription.status = "canceled"
                subscription.ended_at = current_time
                counts["subscriptions_canceled"] += 1
                continue

            if subscription.status == "trialing":
                subscription.status = "expired"
                subscription.ended_at = current_time
                counts["trials_expired"] += 1
                continue

            # Active paid subscription: issue the next-period invoice.
            next_period_end = add_billing_interval(
                period_end,
                subscription.billing_interval,
            )

            new_grace_period_end = current_time + timedelta(
                days=PAST_DUE_GRACE_DAYS
            )

            invoice = await create_invoice(
                session,
                organization_id=subscription.organization_id,
                subscription_id=subscription.id,
                currency=subscription.currency,
                service_period_start=period_end,
                service_period_end=next_period_end,
                due_at=new_grace_period_end,
                billing_reason="subscription_renewal",
                idempotency_key=(
                    f"subscription-renewal:{subscription.id}:"
                    f"{period_end.isoformat()}"
                ),
                line_items=[
                    InvoiceLineItemCreate(
                        description=(
                            f"{subscription.plan_name_snapshot} "
                            f"subscription renewal"
                        ),
                        item_type="subscription_renewal",
                        quantity=1,
                        unit_amount_minor=subscription.unit_amount_minor,
                        details_json={
                            "plan_code": subscription.plan_code_snapshot,
                            "price_version": subscription.price_version,
                            "billing_interval": subscription.billing_interval,
                        },
                    )
                ],
            )

            counts["renewal_invoices_created"] += 1

            if invoice.total_minor == 0:
                # A free renewal has no payment to collect.
                invoice.status = "paid"
                invoice.amount_paid_minor = 0
                invoice.paid_at = current_time

                subscription.current_period_start = period_end
                subscription.current_period_end = next_period_end
                subscription.status = "active"
                subscription.grace_period_ends_at = None
                subscription.ended_at = None

                counts["free_renewals_completed"] += 1
            else:
                subscription.status = "past_due"
                subscription.grace_period_ends_at = new_grace_period_end
                counts["subscriptions_past_due"] += 1

            continue

        if subscription.status == "past_due":
            stored_grace_period_end = subscription.grace_period_ends_at

            if (
                stored_grace_period_end is not None
                and normalize_utc(stored_grace_period_end) <= current_time
            ):
                subscription.status = "unpaid"
                subscription.ended_at = current_time
                counts["subscriptions_unpaid"] += 1

    await session.commit()
    return counts


async def main() -> None:
    async with SessionLocal() as session:
        result = await process_subscription_lifecycle(session)

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
