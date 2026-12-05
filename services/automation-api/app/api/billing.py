"""Organization-scoped subscription, billing and usage API."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api.dependencies import (
    AuthenticatedIdentity,
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.modules.audit_service import record_audit_event
from app.modules.billing_models import (
    BillingProfile,
    Invoice,
    OrganizationSubscription,
    PaymentRecord,
    UsageCounter,
)
from app.modules.billing_schemas import (
    BillingProfileRead,
    BillingProfileUpdate,
    InvoiceRead,
    PaidSubscriptionStartRequest,
    PaymentRead,
    PlanCatalogRead,
    PlanPriceRead,
    SubscriptionCancelRequest,
    SubscriptionRead,
    SubscriptionStartResponse,
    TrialStartRequest,
    UsageCounterRead,
    UsageSummaryRead,
)
from app.modules.billing_service import (
    BillingConflict,
    PlanPriceUnavailable,
    PlanUnavailable,
    cancel_subscription,
    create_paid_subscription,
    create_trial_subscription,
    get_current_subscription,
    list_public_plans,
    reactivate_subscription,
)
from app.modules.usage_service import (
    SubscriptionAccessRequired,
    get_monthly_usage_period,
)
from app.modules.membership_service import (
    can_administer,
    get_active_membership,
)


router = APIRouter(prefix="/api/v1", tags=["billing"])


def ensure_allowed_origin(request: Request) -> None:
    """Reject browser mutations from an untrusted origin."""

    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


async def require_billing_admin(
    session: DatabaseSession,
    identity: AuthenticatedIdentity,
    organization_id: UUID,
) -> None:
    """Only active organization owners and admins may manage billing."""

    membership = await get_active_membership(
        session,
        identity.user.id,
        organization_id,
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    if not can_administer(membership.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization owner or administrator privileges are required.",
        )


@router.get(
    "/billing/plans",
    response_model=list[PlanCatalogRead],
    summary="List public subscription plans",
)
async def get_public_billing_plans(
    session: DatabaseSession,
) -> list[PlanCatalogRead]:
    plans = await list_public_plans(session)

    return [
        PlanCatalogRead(
            id=plan.id,
            code=plan.code,
            name=plan.name,
            description=plan.description,
            trial_days=plan.trial_days,
            prices=[
                PlanPriceRead.model_validate(price)
                for price in plan.prices
                if price.is_active
            ],
            entitlements={
                item.entitlement_key: item.value_json
                for item in plan.entitlements
            },
        )
        for plan in plans
    ]


@router.get(
    "/organizations/{organization_id}/subscription",
    response_model=SubscriptionRead | None,
)
async def get_organization_subscription(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> SubscriptionRead | None:
    await require_billing_admin(session, identity, organization_id)
    subscription = await get_current_subscription(session, organization_id)

    if subscription is None:
        return None

    return SubscriptionRead.from_subscription(subscription)


@router.post(
    "/organizations/{organization_id}/subscriptions/trial",
    response_model=SubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def start_organization_trial(
    organization_id: UUID,
    payload: TrialStartRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> SubscriptionRead:
    ensure_allowed_origin(request)
    await require_billing_admin(session, identity, organization_id)

    try:
        subscription = await create_trial_subscription(
            session,
            organization_id=organization_id,
            user_id=identity.user.id,
            plan_code=payload.plan_code,
            currency=payload.currency,
            billing_interval=payload.billing_interval,
        )
        await session.commit()
        await session.refresh(subscription)
    except PlanUnavailable as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (BillingConflict, PlanPriceUnavailable) as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A subscription or trial already exists for this organization.",
        ) from exc

    return SubscriptionRead.from_subscription(subscription)


@router.post(
    "/organizations/{organization_id}/subscriptions/cancel",
    response_model=SubscriptionRead,
)
async def cancel_organization_subscription(
    organization_id: UUID,
    payload: SubscriptionCancelRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> SubscriptionRead:
    ensure_allowed_origin(request)
    await require_billing_admin(session, identity, organization_id)

    try:
        subscription = await cancel_subscription(
            session,
            organization_id=organization_id,
            user_id=identity.user.id,
            at_period_end=payload.at_period_end,
        )
        await session.commit()
        await session.refresh(subscription)
    except BillingConflict as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return SubscriptionRead.from_subscription(subscription)


@router.post(
    "/organizations/{organization_id}/subscriptions/reactivate",
    response_model=SubscriptionRead,
)
async def reactivate_organization_subscription(
    organization_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> SubscriptionRead:
    ensure_allowed_origin(request)
    await require_billing_admin(session, identity, organization_id)

    try:
        subscription = await reactivate_subscription(
            session,
            organization_id=organization_id,
            user_id=identity.user.id,
        )
        await session.commit()
        await session.refresh(subscription)
    except BillingConflict as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return SubscriptionRead.from_subscription(subscription)


@router.get(
    "/organizations/{organization_id}/billing-profile",
    response_model=BillingProfileRead | None,
)
async def get_billing_profile(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> BillingProfileRead | None:
    await require_billing_admin(session, identity, organization_id)

    profile = await session.scalar(
        select(BillingProfile).where(
            BillingProfile.organization_id == organization_id
        )
    )

    return BillingProfileRead.model_validate(profile) if profile else None


@router.put(
    "/organizations/{organization_id}/billing-profile",
    response_model=BillingProfileRead,
)
async def update_billing_profile(
    organization_id: UUID,
    payload: BillingProfileUpdate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> BillingProfileRead:
    ensure_allowed_origin(request)
    await require_billing_admin(session, identity, organization_id)

    profile = await session.scalar(
        select(BillingProfile)
        .where(BillingProfile.organization_id == organization_id)
        .with_for_update()
    )

    if profile is None:
        profile = BillingProfile(organization_id=organization_id)
        session.add(profile)

    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(profile, field, value)

    await session.flush()

    record_audit_event(
        session,
        action="billing.profile.updated",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="billing_profile",
        resource_id=str(profile.id) if profile.id else None,
        details={"updated_fields": sorted(changes.keys())},
    )

    try:
        await session.commit()
        await session.refresh(profile)
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The billing profile was updated concurrently. Retry the request.",
        ) from exc

    return BillingProfileRead.model_validate(profile)


@router.get(
    "/organizations/{organization_id}/invoices",
    response_model=list[InvoiceRead],
)
async def list_organization_invoices(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=100),
    before: datetime | None = None,
) -> list[InvoiceRead]:
    await require_billing_admin(session, identity, organization_id)

    statement = (
        select(Invoice)
        .options(selectinload(Invoice.line_items))
        .where(Invoice.organization_id == organization_id)
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .limit(limit)
    )

    if before is not None:
        statement = statement.where(Invoice.created_at < before)

    result = await session.scalars(statement)
    return [InvoiceRead.model_validate(item) for item in result.all()]


@router.get(
    "/organizations/{organization_id}/invoices/{invoice_id}",
    response_model=InvoiceRead,
)
async def get_organization_invoice(
    organization_id: UUID,
    invoice_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> InvoiceRead:
    await require_billing_admin(session, identity, organization_id)

    invoice = await session.scalar(
        select(Invoice)
        .options(selectinload(Invoice.line_items))
        .where(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id,
        )
    )

    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not found",
        )

    return InvoiceRead.model_validate(invoice)


@router.get(
    "/organizations/{organization_id}/payments",
    response_model=list[PaymentRead],
)
async def list_organization_payments(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[PaymentRead]:
    await require_billing_admin(session, identity, organization_id)

    result = await session.scalars(
        select(PaymentRecord)
        .where(PaymentRecord.organization_id == organization_id)
        .order_by(PaymentRecord.created_at.desc(), PaymentRecord.id.desc())
        .limit(limit)
    )

    return [PaymentRead.model_validate(item) for item in result.all()]


@router.get(
    "/organizations/{organization_id}/usage",
    response_model=UsageSummaryRead,
)
async def get_organization_usage(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> UsageSummaryRead:
    await require_billing_admin(session, identity, organization_id)

    subscription = await get_current_subscription(
        session,
        organization_id,
    )

    if subscription is None:
        return UsageSummaryRead(
            subscription=None,
            entitlements={},
            counters=[],
        )

    # For active subscriptions, report the current monthly usage window.
    # A yearly subscription has twelve independent usage windows.
    if subscription.status in {"active", "trialing", "past_due"}:
        try:
            usage_period_start, _ = get_monthly_usage_period(
                subscription,
                datetime.now(UTC),
            )
        except SubscriptionAccessRequired:
            # An expired grace period may still need to display the last
            # recorded usage. Do not make the usage summary fail.
            latest_period = await session.scalar(
                select(UsageCounter.period_start)
                .where(
                    UsageCounter.organization_id == organization_id,
                    UsageCounter.subscription_id == subscription.id,
                )
                .order_by(UsageCounter.period_start.desc())
                .limit(1)
            )
            usage_period_start = (
                latest_period or subscription.current_period_start
            )
    else:
        latest_period = await session.scalar(
            select(UsageCounter.period_start)
            .where(
                UsageCounter.organization_id == organization_id,
                UsageCounter.subscription_id == subscription.id,
            )
            .order_by(UsageCounter.period_start.desc())
            .limit(1)
        )
        usage_period_start = (
            latest_period or subscription.current_period_start
        )

    counters = await session.scalars(
        select(UsageCounter)
        .where(
            UsageCounter.organization_id == organization_id,
            UsageCounter.subscription_id == subscription.id,
            UsageCounter.period_start == usage_period_start,
        )
        .order_by(UsageCounter.entitlement_key)
    )

    return UsageSummaryRead(
        subscription=SubscriptionRead.from_subscription(subscription),
        entitlements=subscription.entitlements_snapshot,
        counters=[
            UsageCounterRead.model_validate(counter)
            for counter in counters.all()
        ],
    )


@router.get(
    "/organizations/{organization_id}/subscriptions",
    response_model=list[SubscriptionRead],
    summary="List subscription history for an organization",
)
async def list_organization_subscription_history(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[SubscriptionRead]:
    await require_billing_admin(session, identity, organization_id)

    result = await session.scalars(
        select(OrganizationSubscription)
        .where(
            OrganizationSubscription.organization_id == organization_id
        )
        .order_by(
            OrganizationSubscription.created_at.desc(),
            OrganizationSubscription.id.desc(),
        )
        .limit(100)
    )

    return [
        SubscriptionRead.from_subscription(item)
        for item in result.all()
    ]


@router.post(
    "/organizations/{organization_id}/subscriptions/purchase",
    response_model=SubscriptionStartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a paid subscription and create its initial invoice",
)
async def purchase_organization_subscription(
    organization_id: UUID,
    payload: PaidSubscriptionStartRequest,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> SubscriptionStartResponse:
    """Create an incomplete subscription that awaits verified payment."""

    ensure_allowed_origin(request)
    await require_billing_admin(session, identity, organization_id)

    try:
        subscription, invoice = await create_paid_subscription(
            session,
            organization_id=organization_id,
            user_id=identity.user.id,
            plan_code=payload.plan_code,
            currency=payload.currency,
            billing_interval=payload.billing_interval,
        )
        await session.commit()

    except PlanUnavailable as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except (
        BillingConflict,
        PlanPriceUnavailable,
    ) as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A subscription or initial invoice already exists "
                "for this organization."
            ),
        ) from exc

    # Reload the invoice with its line items for response serialization.
    invoice_result = await session.scalar(
        select(Invoice)
        .options(selectinload(Invoice.line_items))
        .where(
            Invoice.id == invoice.id,
            Invoice.organization_id == organization_id,
        )
    )

    if invoice_result is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The subscription invoice could not be loaded.",
        )

    return SubscriptionStartResponse(
        subscription=SubscriptionRead.from_subscription(subscription),
        invoice=InvoiceRead.model_validate(invoice_result),
        payment_required=(
            invoice_result.total_minor > 0
            and invoice_result.status != "paid"
        ),
        message=(
            "Your subscription and initial invoice have been created. "
            "The plan will become active after payment is verified."
        ),
    )
