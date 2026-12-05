"""Organization-scoped integration management and connector test API."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import AuthenticatedIdentity, CsrfProtectedIdentity, CurrentIdentity, DatabaseSession
from app.core.config import settings
from app.modules.audit_service import record_audit_event
from app.modules.connectors.base import ConnectorError
from app.modules.connector_runtime import resolve_connector
from app.modules.identity_models import OrganizationMembership
from app.modules.integration_management_schemas import IntegrationCreateRequest, IntegrationCredentialsUpdate, IntegrationOperationResponse, IntegrationRead, IntegrationUpdateRequest
from app.modules.integration_models import IntegrationConnection
from app.modules.integration_security import IntegrationEncryptionError
from app.modules.integration_service import IntegrationConfigurationError, IntegrationConflict, IntegrationNotFound, IntegrationNotReady, IntegrationQuotaExceeded, create_integration, disable_integration, enable_integration, get_integration, list_integrations, rotate_integration_credentials, update_integration, delete_integration
from app.modules.membership_service import can_administer, can_read, get_active_membership

router = APIRouter(prefix="/api/v1", tags=["integrations"])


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
        raise HTTPException(status_code=403, detail="Your organization role cannot perform this integration operation")
    return member


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, IntegrationNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, IntegrationQuotaExceeded):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, IntegrationNotReady):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, IntegrationConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, IntegrationConfigurationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, IntegrationEncryptionError):
        return HTTPException(status_code=503, detail="Integration secret storage is not available.")
    if isinstance(exc, ConnectorError):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=500, detail="The integration operation failed.")


@router.post("/organizations/{organization_id}/integrations", response_model=IntegrationRead, status_code=201)
async def create_organization_integration(organization_id: UUID, payload: IntegrationCreateRequest, request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        connection = await create_integration(
            session, organization_id=organization_id, actor_user_id=identity.user.id,
            provider=payload.provider, name=payload.name, base_url=payload.base_url,
            config=payload.config, credentials=payload.credentials,
        )
        record_audit_event(session, action="integration.created", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(connection.id),
            details={"provider": connection.provider, "name": connection.name})
        await session.commit()
        await session.refresh(connection)
    except (IntegrationNotFound, IntegrationQuotaExceeded, IntegrationConflict, IntegrationConfigurationError, IntegrationEncryptionError) as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="An integration with this name already exists.") from exc
    return IntegrationRead.from_connection(connection)


@router.get("/organizations/{organization_id}/integrations", response_model=list[IntegrationRead])
async def get_organization_integrations(organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession) -> list[IntegrationRead]:
    await _membership(session, identity, organization_id, admin=False)
    rows = await list_integrations(session, organization_id=organization_id)
    return [IntegrationRead.from_connection(row) for row in rows]


@router.get("/organizations/{organization_id}/integrations/{integration_id}", response_model=IntegrationRead)
async def get_organization_integration(organization_id: UUID, integration_id: UUID, identity: CurrentIdentity, session: DatabaseSession) -> IntegrationRead:
    await _membership(session, identity, organization_id, admin=False)
    try:
        row = await get_integration(session, organization_id=organization_id, integration_id=integration_id)
    except IntegrationNotFound as exc:
        raise _map_error(exc) from exc
    return IntegrationRead.from_connection(row)


@router.patch("/organizations/{organization_id}/integrations/{integration_id}", response_model=IntegrationRead)
async def update_organization_integration(organization_id: UUID, integration_id: UUID, payload: IntegrationUpdateRequest, request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationRead:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await update_integration(session, organization_id=organization_id, integration_id=integration_id,
            actor_user_id=identity.user.id, name=payload.name, base_url=payload.base_url, config=payload.config)
        record_audit_event(session, action="integration.configuration.updated", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id),
            details={"updated_fields": sorted(payload.model_dump(exclude_unset=True).keys())})
        await session.commit()
        await session.refresh(row)
    except (IntegrationNotFound, IntegrationConfigurationError) as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="An integration with this name already exists.") from exc
    return IntegrationRead.from_connection(row)


@router.put("/organizations/{organization_id}/integrations/{integration_id}/credentials", response_model=IntegrationOperationResponse)
async def rotate_organization_integration_credentials(organization_id: UUID, integration_id: UUID, payload: IntegrationCredentialsUpdate, request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationOperationResponse:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await rotate_integration_credentials(session, organization_id=organization_id,
            integration_id=integration_id, actor_user_id=identity.user.id, credentials=payload.credentials)
        record_audit_event(session, action="integration.credentials.rotated", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id),
            details={"credential_version": row.version})
        await session.commit()
        await session.refresh(row)
    except (IntegrationNotFound, IntegrationConfigurationError, IntegrationEncryptionError) as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    return IntegrationOperationResponse(integration=IntegrationRead.from_connection(row), message="Integration credentials were rotated.")


@router.post("/organizations/{organization_id}/integrations/{integration_id}/disable", response_model=IntegrationOperationResponse)
async def disable_organization_integration(organization_id: UUID, integration_id: UUID, request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationOperationResponse:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await disable_integration(session, organization_id=organization_id, integration_id=integration_id, actor_user_id=identity.user.id)
        record_audit_event(session, action="integration.disabled", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id))
        await session.commit()
        await session.refresh(row)
    except IntegrationNotFound as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    return IntegrationOperationResponse(integration=IntegrationRead.from_connection(row), message="Integration disabled.")


@router.post("/organizations/{organization_id}/integrations/{integration_id}/test", response_model=IntegrationOperationResponse)
async def test_organization_integration(organization_id: UUID, integration_id: UUID, request: Request, identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationOperationResponse:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await get_integration(
            session, organization_id=organization_id,
            integration_id=integration_id, lock=True,
        )
        _, connector = await resolve_connector(
            session, organization_id=organization_id,
            integration_id=integration_id,
            allow_unverified=True,
        )
        try:
            await connector.health_check()
        finally:
            await connector.aclose()
        row.status = "connected"
        row.last_connected_at = datetime.now(UTC)
        row.last_checked_at = row.last_connected_at
        row.last_error_code = None
        record_audit_event(session, action="integration.connection.tested", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id), details={"result": "connected"})
        await session.commit()
        await session.refresh(row)
        return IntegrationOperationResponse(integration=IntegrationRead.from_connection(row), message="The integration connection is healthy.")
    except (IntegrationNotFound, IntegrationEncryptionError, IntegrationQuotaExceeded, IntegrationConfigurationError) as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    except ConnectorError as exc:
        row.status = "error"
        row.last_checked_at = datetime.now(UTC)
        row.last_error_code = exc.code if isinstance(exc, ConnectorError) else "credential_decryption_failed"
        record_audit_event(session, action="integration.connection.tested", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id), details={"result": "failed", "error_code": row.last_error_code})
        await session.commit()
        raise _map_error(exc) from exc


@router.get("/organizations/{organization_id}/integrations/{integration_id}/products")
async def get_integration_products(organization_id: UUID, integration_id: UUID, identity: CurrentIdentity, session: DatabaseSession, search: str | None = Query(default=None, min_length=1, max_length=120)) -> dict[str, object]:
    await _membership(session, identity, organization_id, admin=False)
    try:
        _, connector = await resolve_connector(
            session, organization_id=organization_id,
            integration_id=integration_id,
        )
    except (IntegrationNotFound, IntegrationNotReady, IntegrationQuotaExceeded, IntegrationEncryptionError, IntegrationConfigurationError) as exc:
        raise _map_error(exc) from exc
    try:
        page = await connector.list_products(search=search)
        return page.model_dump(mode="json")
    except ConnectorError as exc:
        raise _map_error(exc) from exc
    finally:
        await connector.aclose()


@router.post("/organizations/{organization_id}/integrations/{integration_id}/enable", response_model=IntegrationOperationResponse)
async def enable_organization_integration(organization_id: UUID, integration_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession) -> IntegrationOperationResponse:
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        row = await enable_integration(session, organization_id=organization_id,
            integration_id=integration_id, actor_user_id=identity.user.id)
        record_audit_event(session, action="integration.enabled", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration", resource_id=str(row.id))
        await session.commit()
        await session.refresh(row)
    except (IntegrationNotFound, IntegrationQuotaExceeded) as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    return IntegrationOperationResponse(integration=IntegrationRead.from_connection(row), message="Integration enabled. Run a connection test before use.")


@router.delete(
    "/organizations/{organization_id}/integrations/{integration_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_organization_integration(
    organization_id: UUID, integration_id: UUID, request: Request,
    identity: CsrfProtectedIdentity, session: DatabaseSession,
) -> Response:
    """Permanently disconnect a tenant integration and erase its stored secret."""
    ensure_allowed_origin(request)
    await _membership(session, identity, organization_id, admin=True)
    try:
        deleted_id = await delete_integration(
            session, organization_id=organization_id, integration_id=integration_id,
        )
        record_audit_event(
            session, action="integration.deleted", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="integration",
            resource_id=str(deleted_id),
        )
        await session.commit()
    except IntegrationNotFound as exc:
        await session.rollback()
        raise _map_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
