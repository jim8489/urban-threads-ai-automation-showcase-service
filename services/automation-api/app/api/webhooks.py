"""Signed inbound webhooks and tenant-managed outbound subscriptions."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import AuthenticatedIdentity, CsrfProtectedIdentity, CurrentIdentity, DatabaseSession
from app.core.config import settings
from app.modules.audit_service import record_audit_event
from app.modules.identity_models import OrganizationMembership
from app.modules.integration_models import InboundWebhookEndpoint, InboundWebhookEvent, OutboundWebhookSubscription, WebhookDelivery
from app.modules.membership_service import can_administer, can_read, get_active_membership
from app.modules.webhook_schemas import InboundEndpointCreate, InboundEndpointCreated, InboundEndpointRead, OutboundSubscriptionCreate, OutboundSubscriptionCreated, OutboundSubscriptionRead, WebhookDeliveryRead, WebhookEventRead
from app.modules.webhook_security import WebhookSignatureError
from app.modules.webhook_service import read_inbound_event_payload
from app.modules.integration_security import IntegrationEncryptionError
from app.modules.integration_service import IntegrationQuotaExceeded
from app.modules.webhook_service import WebhookConfigurationError, WebhookNotFound, WebhookRateLimitExceeded, accept_inbound_event, create_inbound_endpoint, create_outbound_subscription, disable_inbound_endpoint, disable_outbound_subscription, retry_dead_letter_delivery, retry_inbound_event, enable_inbound_endpoint, enable_outbound_subscription, rotate_inbound_secret, rotate_outbound_secret

router = APIRouter(prefix="/api/v1", tags=["webhooks"])


def ensure_allowed_origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


async def _membership(session: DatabaseSession, identity: AuthenticatedIdentity, organization_id: UUID, *, admin: bool) -> OrganizationMembership:
    member = await get_active_membership(session, identity.user.id, organization_id)
    if member is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    allowed = can_administer(member.role) if admin else can_read(member.role)
    if not allowed:
        raise HTTPException(status_code=403, detail="Your organization role cannot perform this webhook operation")
    return member


def _endpoint_read(item: InboundWebhookEndpoint) -> InboundEndpointRead:
    return InboundEndpointRead(id=item.id, organization_id=item.organization_id, name=item.name,
        provider=item.provider, status=item.status, version=item.version, created_at=item.created_at)


def _subscription_read(item: OutboundWebhookSubscription) -> OutboundSubscriptionRead:
    return OutboundSubscriptionRead(id=item.id, organization_id=item.organization_id, name=item.name,
        target_url=item.target_url, event_types=item.event_types, status=item.status,
        version=item.version, created_at=item.created_at)


@router.post("/organizations/{organization_id}/webhooks/inbound-endpoints", response_model=InboundEndpointCreated, status_code=201)
async def create_organization_inbound_endpoint(organization_id: UUID, payload: InboundEndpointCreate, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> InboundEndpointCreated:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        endpoint, secret = await create_inbound_endpoint(session, organization_id=organization_id,
            actor_user_id=identity.user.id, name=payload.name, provider=payload.provider)
        record_audit_event(session, action="webhook.inbound_endpoint.created", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="inbound_webhook_endpoint", resource_id=str(endpoint.id))
        await session.commit()
        await session.refresh(endpoint)
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="An inbound endpoint with this name already exists.") from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except WebhookConfigurationError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrationEncryptionError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="Webhook secret storage is unavailable.") from exc
    return InboundEndpointCreated(endpoint=_endpoint_read(endpoint), signing_secret=secret,
        message="Copy this signing secret now. It will not be returned again.")


@router.get("/organizations/{organization_id}/webhooks/inbound-endpoints", response_model=list[InboundEndpointRead])
async def list_organization_inbound_endpoints(organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession) -> list[InboundEndpointRead]:
    await _membership(session, identity, organization_id, admin=False)
    result = await session.scalars(select(InboundWebhookEndpoint).where(
        InboundWebhookEndpoint.organization_id == organization_id).order_by(InboundWebhookEndpoint.created_at.desc()))
    return [_endpoint_read(item) for item in result.all()]


@router.put("/organizations/{organization_id}/webhooks/inbound-endpoints/{endpoint_id}/secret", response_model=InboundEndpointCreated)
async def rotate_organization_inbound_secret(organization_id: UUID, endpoint_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> InboundEndpointCreated:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        endpoint, secret = await rotate_inbound_secret(session, organization_id=organization_id, endpoint_id=endpoint_id)
        record_audit_event(session, action="webhook.inbound_endpoint.secret_rotated", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="inbound_webhook_endpoint", resource_id=str(endpoint.id))
        await session.commit()
        await session.refresh(endpoint)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationEncryptionError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="Webhook secret storage is unavailable.") from exc
    return InboundEndpointCreated(endpoint=_endpoint_read(endpoint), signing_secret=secret,
        message="The signing secret was rotated. Update the sending system immediately.")


@router.post("/organizations/{organization_id}/webhooks/inbound-endpoints/{endpoint_id}/disable", response_model=InboundEndpointRead)
async def disable_organization_inbound_endpoint(organization_id: UUID, endpoint_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> InboundEndpointRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        endpoint = await disable_inbound_endpoint(session, organization_id=organization_id, endpoint_id=endpoint_id)
        record_audit_event(session, action="webhook.inbound_endpoint.disabled", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="inbound_webhook_endpoint", resource_id=str(endpoint.id))
        await session.commit()
        await session.refresh(endpoint)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _endpoint_read(endpoint)


@router.post("/organizations/{organization_id}/webhooks/outbound-subscriptions", response_model=OutboundSubscriptionCreated, status_code=201)
async def create_organization_outbound_subscription(organization_id: UUID, payload: OutboundSubscriptionCreate,
    request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> OutboundSubscriptionCreated:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        subscription, secret = await create_outbound_subscription(session, organization_id=organization_id,
            actor_user_id=identity.user.id, name=payload.name, target_url=payload.target_url,
            event_types=payload.event_types)
        record_audit_event(session, action="webhook.outbound_subscription.created", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="outbound_webhook_subscription", resource_id=str(subscription.id),
            details={"event_types": subscription.event_types})
        await session.commit()
        await session.refresh(subscription)
    except (WebhookConfigurationError, IntegrationEncryptionError, IntegrationQuotaExceeded, IntegrityError) as exc:
        await session.rollback()
        if isinstance(exc, IntegrationQuotaExceeded):
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if isinstance(exc, IntegrityError):
            raise HTTPException(status_code=409, detail="The outbound webhook subscription could not be created.") from exc
        if isinstance(exc, IntegrationEncryptionError):
            raise HTTPException(status_code=503, detail="Webhook secret storage is unavailable.") from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return OutboundSubscriptionCreated(subscription=_subscription_read(subscription), signing_secret=secret,
        message="Copy this signing secret now. It will not be returned again.")


@router.get("/organizations/{organization_id}/webhooks/outbound-subscriptions", response_model=list[OutboundSubscriptionRead])
async def list_organization_outbound_subscriptions(organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession) -> list[OutboundSubscriptionRead]:
    await _membership(session, identity, organization_id, admin=False)
    result = await session.scalars(select(OutboundWebhookSubscription).where(
        OutboundWebhookSubscription.organization_id == organization_id).order_by(OutboundWebhookSubscription.created_at.desc()))
    return [_subscription_read(item) for item in result.all()]


@router.put("/organizations/{organization_id}/webhooks/outbound-subscriptions/{subscription_id}/secret", response_model=OutboundSubscriptionCreated)
async def rotate_organization_outbound_secret(organization_id: UUID, subscription_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> OutboundSubscriptionCreated:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        subscription, secret = await rotate_outbound_secret(session, organization_id=organization_id, subscription_id=subscription_id)
        record_audit_event(session, action="webhook.outbound_subscription.secret_rotated", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="outbound_webhook_subscription", resource_id=str(subscription.id))
        await session.commit()
        await session.refresh(subscription)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationEncryptionError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="Webhook secret storage is unavailable.") from exc
    return OutboundSubscriptionCreated(subscription=_subscription_read(subscription), signing_secret=secret,
        message="The signing secret was rotated. Update the receiving system immediately.")


@router.post("/organizations/{organization_id}/webhooks/outbound-subscriptions/{subscription_id}/disable", response_model=OutboundSubscriptionRead)
async def disable_organization_outbound_subscription(organization_id: UUID, subscription_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> OutboundSubscriptionRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        subscription = await disable_outbound_subscription(session, organization_id=organization_id, subscription_id=subscription_id)
        record_audit_event(session, action="webhook.outbound_subscription.disabled", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="outbound_webhook_subscription", resource_id=str(subscription.id))
        await session.commit()
        await session.refresh(subscription)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _subscription_read(subscription)


@router.get("/organizations/{organization_id}/webhooks/inbound-events", response_model=list[WebhookEventRead])
async def list_organization_inbound_events(organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession, limit: int = 50) -> list[WebhookEventRead]:
    await _membership(session, identity, organization_id, admin=True)
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    result = await session.scalars(select(InboundWebhookEvent).where(
        InboundWebhookEvent.organization_id == organization_id).order_by(InboundWebhookEvent.received_at.desc()).limit(limit))
    return [
        WebhookEventRead(
            id=item.id, endpoint_id=item.endpoint_id,
            provider_event_id=item.provider_event_id, event_type=item.event_type,
            payload_json=read_inbound_event_payload(item), status=item.status,
            attempt_count=item.attempt_count, last_error_code=item.last_error_code,
            received_at=item.received_at, next_attempt_at=item.next_attempt_at,
            processed_at=item.processed_at,
        )
        for item in result.all()
    ]


@router.get("/organizations/{organization_id}/webhooks/deliveries", response_model=list[WebhookDeliveryRead])
async def list_organization_webhook_deliveries(organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession, limit: int = 50) -> list[WebhookDeliveryRead]:
    await _membership(session, identity, organization_id, admin=False)
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    result = await session.scalars(select(WebhookDelivery).where(
        WebhookDelivery.organization_id == organization_id).order_by(WebhookDelivery.created_at.desc()).limit(limit))
    return [WebhookDeliveryRead.model_validate(item, from_attributes=True) for item in result.all()]


@router.post("/webhooks/inbound/{endpoint_id}", status_code=202)
async def receive_inbound_webhook(endpoint_id: UUID, request: Request, session: DatabaseSession) -> dict[str, str]:
    content_length = request.headers.get("Content-Length")
    if content_length and content_length.isdigit() and int(content_length) > settings.webhook_max_payload_bytes:
        raise HTTPException(status_code=413, detail="Webhook payload is too large.")
    content_encoding = request.headers.get("Content-Encoding", "identity").strip().lower()
    if content_encoding not in {"", "identity"}:
        raise HTTPException(status_code=415, detail="Compressed webhook bodies are not supported.")
    media_type = request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(status_code=415, detail="Webhook content type must be application/json.")
    chunks: list[bytes] = []
    body_size = 0
    async for chunk in request.stream():
        body_size += len(chunk)
        if body_size > settings.webhook_max_payload_bytes:
            raise HTTPException(status_code=413, detail="Webhook payload is too large.")
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    try:
        event, duplicate = await accept_inbound_event(
            session, endpoint_id=endpoint_id,
            provider_event_id=request.headers.get("X-Webhook-Event-Id", ""),
            event_type=request.headers.get("X-Webhook-Event-Type", ""),
            timestamp_header=request.headers.get("X-Webhook-Timestamp", ""),
            signature_header=request.headers.get("X-Webhook-Signature", ""),
            raw_body=raw_body,
        )
        await session.commit()
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail="Webhook endpoint not found.") from exc
    except WebhookSignatureError as exc:
        await session.rollback()
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except WebhookRateLimitExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": "60"}) from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except WebhookConfigurationError as exc:
        await session.rollback()
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except IntegrationEncryptionError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="Webhook secret storage is unavailable.") from exc
    return {"status": "duplicate" if duplicate else "accepted"}


@router.post("/organizations/{organization_id}/webhooks/deliveries/{delivery_id}/retry", response_model=WebhookDeliveryRead)
async def retry_organization_webhook_delivery(organization_id: UUID, delivery_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> WebhookDeliveryRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await retry_dead_letter_delivery(session, organization_id=organization_id, delivery_id=delivery_id)
        record_audit_event(session, action="webhook.delivery.replayed", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="webhook_delivery", resource_id=str(row.id))
        await session.commit()
        await session.refresh(row)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WebhookConfigurationError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return WebhookDeliveryRead.model_validate(row, from_attributes=True)



@router.post("/organizations/{organization_id}/webhooks/inbound-endpoints/{endpoint_id}/enable", response_model=InboundEndpointRead)
async def enable_organization_inbound_endpoint(
    organization_id: UUID, endpoint_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession,
) -> InboundEndpointRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        endpoint = await enable_inbound_endpoint(
            session, organization_id=organization_id, endpoint_id=endpoint_id
        )
        record_audit_event(
            session, action="webhook.inbound_endpoint.enabled",
            actor_user_id=identity.user.id, organization_id=organization_id,
            resource_type="inbound_webhook_endpoint", resource_id=str(endpoint.id),
        )
        await session.commit()
        await session.refresh(endpoint)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _endpoint_read(endpoint)


@router.post("/organizations/{organization_id}/webhooks/outbound-subscriptions/{subscription_id}/enable", response_model=OutboundSubscriptionRead)
async def enable_organization_outbound_subscription(
    organization_id: UUID, subscription_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession,
) -> OutboundSubscriptionRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        subscription = await enable_outbound_subscription(
            session, organization_id=organization_id, subscription_id=subscription_id
        )
        record_audit_event(
            session, action="webhook.outbound_subscription.enabled",
            actor_user_id=identity.user.id, organization_id=organization_id,
            resource_type="outbound_webhook_subscription", resource_id=str(subscription.id),
        )
        await session.commit()
        await session.refresh(subscription)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntegrationQuotaExceeded as exc:
        await session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _subscription_read(subscription)


@router.post("/organizations/{organization_id}/webhooks/inbound-events/{event_id}/retry", response_model=WebhookEventRead)
async def retry_organization_inbound_event(
    organization_id: UUID, event_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession,
) -> WebhookEventRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        event = await retry_inbound_event(
            session, organization_id=organization_id, event_id=event_id
        )
        record_audit_event(
            session, action="webhook.inbound_event.replayed",
            actor_user_id=identity.user.id, organization_id=organization_id,
            resource_type="inbound_webhook_event", resource_id=str(event.id),
        )
        await session.commit()
        await session.refresh(event)
    except WebhookNotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WebhookConfigurationError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return WebhookEventRead(
        id=event.id, endpoint_id=event.endpoint_id,
        provider_event_id=event.provider_event_id, event_type=event.event_type,
        payload_json=read_inbound_event_payload(event), status=event.status,
        attempt_count=event.attempt_count, last_error_code=event.last_error_code,
        received_at=event.received_at, next_attempt_at=event.next_attempt_at,
        processed_at=event.processed_at,
    )
