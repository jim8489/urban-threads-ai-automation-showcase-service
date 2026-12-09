"""Authenticated tenant AI management and anonymous public widget endpoints."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import (
    APIRouter, Body, File, Header, HTTPException, Query, Request, Response, UploadFile,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.responses import StreamingResponse

from app.api.dependencies import (
    AuthenticatedIdentity,
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.db.session import SessionLocal
from app.modules.ai_models import AIMessage, AISettings, KnowledgeDocument, WidgetInstallation
from app.modules.ai_schemas import (
    AIActionApprovalRead,
    AIActionRejectRequest,
    AIConversationRead,
    AIMessageRead,
    AISettingsRead,
    AISettingsUpdate,
    AIStaffReplyCreate,
    KnowledgeDocumentCreate,
    KnowledgeDocumentRead,
    WidgetHistoryRead,
    WidgetInstallationCreate,
    WidgetInstallationCreated,
    WidgetInstallationRead,
    WidgetMessageCreate,
    WidgetMessageRead,
    WidgetSessionRead,
)
from app.modules.knowledge_ingestion import KnowledgeIngestionError, ingest_knowledge_file
from app.modules.audit_service import record_audit_event
from app.modules.ai_service import (
    AIAuthenticationError,
    AIConfigurationError,
    AIConflict,
    AINotFound,
    AIOriginError,
    AIQuotaError,
    approve_action_approval,
    create_knowledge_document,
    create_widget_installation,
    create_widget_session,
    delete_knowledge_document,
    disable_widget_installation,
    get_or_create_ai_settings,
    get_widget_by_public_key,
    get_widget_conversation,
    get_widget_history,
    list_action_approvals,
    list_ai_conversations,
    list_conversation_messages,
    list_knowledge_documents,
    list_widget_installations,
    reject_action_approval,
    send_staff_reply,
    send_widget_message,
    update_ai_settings,
    update_conversation_status,
    validate_widget_origin,
)
from app.modules.identity_models import OrganizationMembership
from app.modules.membership_service import (
    can_administer,
    can_read,
    can_write,
    get_active_membership,
)
from app.modules.usage_service import (
    FeatureNotIncluded,
    SubscriptionAccessRequired,
    UsageLimitExceeded,
    assert_feature_enabled,
)

router = APIRouter(tags=["AI automation"])

# PATCH234_KNOWLEDGE_FILE_ROUTE

# This file is a source fragment copied into app/api/ai.py by the installer.
@router.post(
    "/api/v1/organizations/{organization_id}/ai/knowledge-files",
    response_model=KnowledgeDocumentRead,
    status_code=201,
)
async def upload_knowledge_file(
    organization_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
    file: UploadFile = File(...),  # noqa: B008
) -> KnowledgeDocumentRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    await assert_feature_enabled(
        session, organization_id=organization_id, entitlement_key="knowledge_assistant"
    )
    filename = file.filename or "knowledge.txt"
    raw = await file.read(10 * 1024 * 1024 + 1)
    await file.close()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Knowledge file exceeds the 10 MB upload limit")
    try:
        row = await ingest_knowledge_file(
            session, organization_id=organization_id, actor_user_id=identity.user.id,
            filename=filename,
            content_type=file.content_type or "application/octet-stream",
            raw=raw,
        )
        record_audit_event(
            session, action="ai.knowledge_file.ingested", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="ai_knowledge_document",
            resource_id=str(row.id),
            details={"filename": row.source_filename, "chunk_count": row.chunk_count},
        )
        await session.commit()
        await session.refresh(row)
        return KnowledgeDocumentRead.model_validate(row, from_attributes=True)
    except KnowledgeIngestionError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="This knowledge source already exists.") from exc


@router.post(
    "/api/v1/organizations/{organization_id}/ai/knowledge-files/{document_id}/archive",
    status_code=200,
)
async def archive_knowledge_file(
    organization_id: UUID,
    document_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> dict[str, Any]:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    row = await session.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.organization_id == organization_id,
        KnowledgeDocument.id == document_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Knowledge source not found")
    if row.archived_at is None:
        row.archived_at = datetime.now(UTC)
        record_audit_event(
            session, action="ai.knowledge_file.archived", actor_user_id=identity.user.id,
            organization_id=organization_id, resource_type="ai_knowledge_document",
            resource_id=str(row.id),
        )
        await session.commit()
        await session.refresh(row)
    return {"id": str(row.id), "archived_at": row.archived_at}



def ensure_allowed_origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


def validate_widget_request_origin(
    request: Request,
    allowed_origins: list[str],
) -> None:
    """Require both the iframe and embedding website to be allowlisted."""

    validate_widget_origin(
        request.headers.get("Origin"),
        allowed_origins,
    )

    host_origin = request.headers.get("X-Widget-Host-Origin")

    if not host_origin:
        raise AIOriginError(
            "The widget request must include its embedding website origin."
        )

    validate_widget_origin(
        host_origin,
        allowed_origins,
    )


async def require_member(
    session: DatabaseSession,
    identity: AuthenticatedIdentity,
    organization_id: UUID,
    *,
    admin: bool = False,
) -> OrganizationMembership:
    membership = await get_active_membership(session, identity.user.id, organization_id)
    if membership is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    allowed = can_administer(membership.role) if admin else can_read(membership.role)
    if not allowed:
        raise HTTPException(
            status_code=403, detail="Your organization role cannot perform this AI operation"
        )
    return membership


def map_ai_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AINotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (AIAuthenticationError, AIOriginError)):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AIQuotaError):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        code = 429 if exc.retry_after else 403
        return HTTPException(status_code=code, detail=str(exc), headers=headers)
    if isinstance(exc, AIConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, AIConfigurationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, (SubscriptionAccessRequired, FeatureNotIncluded)):
        return HTTPException(
            status_code=403, detail="Your subscription does not include this AI feature."
        )
    if isinstance(exc, UsageLimitExceeded):
        return HTTPException(status_code=429, detail="Your plan's AI usage limit has been reached.")
    return HTTPException(status_code=500, detail="The AI operation failed.")


def settings_read(row: AISettings) -> AISettingsRead:
    return AISettingsRead(
        id=row.id,
        organization_id=row.organization_id,
        integration_id=row.integration_id,
        is_enabled=row.is_enabled,
        assistant_name=row.assistant_name,
        welcome_message=row.welcome_message,
        system_instructions=row.system_instructions,
        updated_at=row.updated_at,
    )


def widget_read(row: WidgetInstallation) -> WidgetInstallationRead:
    return WidgetInstallationRead(
        id=row.id,
        name=row.name,
        key_hint=f"{row.public_key_prefix}…",
        allowed_origins=row.allowed_origins,
        is_active=row.is_active,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
    )


@router.get("/api/v1/organizations/{organization_id}/ai/settings", response_model=AISettingsRead)
async def get_organization_ai_settings(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> AISettingsRead:
    await require_member(session, identity, organization_id)
    row = await get_or_create_ai_settings(session, organization_id=organization_id)
    await session.commit()
    await session.refresh(row)
    return settings_read(row)


@router.put("/api/v1/organizations/{organization_id}/ai/settings", response_model=AISettingsRead)
async def put_organization_ai_settings(
    organization_id: UUID,
    payload: AISettingsUpdate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AISettingsRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        row = await update_ai_settings(
            session,
            organization_id=organization_id,
            actor_user_id=identity.user.id,
            integration_id=payload.integration_id,
            is_enabled=payload.is_enabled,
            assistant_name=payload.assistant_name,
            welcome_message=payload.welcome_message,
            system_instructions=payload.system_instructions,
        )
        await session.commit()
        await session.refresh(row)
        return settings_read(row)
    except (AIConfigurationError, AINotFound) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get(
    "/api/v1/organizations/{organization_id}/ai/knowledge-documents",
    response_model=list[KnowledgeDocumentRead],
)
async def get_knowledge_documents(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[KnowledgeDocumentRead]:
    await require_member(session, identity, organization_id)
    rows = await list_knowledge_documents(session, organization_id=organization_id)
    return [KnowledgeDocumentRead.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/api/v1/organizations/{organization_id}/ai/knowledge-documents",
    response_model=KnowledgeDocumentRead,
    status_code=201,
)
async def post_knowledge_document(
    organization_id: UUID,
    payload: KnowledgeDocumentCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> KnowledgeDocumentRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        await assert_feature_enabled(
            session, organization_id=organization_id, entitlement_key="knowledge_assistant"
        )
        row = await create_knowledge_document(
            session,
            organization_id=organization_id,
            actor_user_id=identity.user.id,
            title=payload.title,
            content=payload.content,
        )
        await session.commit()
        await session.refresh(row)
        return KnowledgeDocumentRead.model_validate(row, from_attributes=True)
    except (
        AIConfigurationError,
        AIConflict,
        SubscriptionAccessRequired,
        FeatureNotIncluded,
    ) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409, detail="This knowledge source already exists."
        ) from exc


@router.delete(
    "/api/v1/organizations/{organization_id}/ai/knowledge-documents/{document_id}", status_code=204
)
async def remove_knowledge_document(
    organization_id: UUID,
    document_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> Response:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        await delete_knowledge_document(
            session,
            organization_id=organization_id,
            document_id=document_id,
            actor_user_id=identity.user.id,
        )
        await session.commit()
    except AINotFound as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc
    return Response(status_code=204)


@router.post(
    "/api/v1/organizations/{organization_id}/ai/widget-keys",
    response_model=WidgetInstallationCreated,
    status_code=201,
)
async def post_widget_key(
    organization_id: UUID,
    payload: WidgetInstallationCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> WidgetInstallationCreated:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        await assert_feature_enabled(
            session, organization_id=organization_id, entitlement_key="ai_customer_support"
        )
        row, public_key = await create_widget_installation(
            session,
            organization_id=organization_id,
            actor_user_id=identity.user.id,
            name=payload.name,
            allowed_origins=payload.allowed_origins,
        )
        await session.commit()
        await session.refresh(row)
        result = widget_read(row).model_dump()
        return WidgetInstallationCreated(
            **result,
            public_key=public_key,
            message="Copy this public key now. It is shown only once.",
        )
    except (
        AIConfigurationError,
        AIOriginError,
        SubscriptionAccessRequired,
        FeatureNotIncluded,
    ) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get(
    "/api/v1/organizations/{organization_id}/ai/widget-keys",
    response_model=list[WidgetInstallationRead],
)
async def get_widget_keys(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[WidgetInstallationRead]:
    await require_member(session, identity, organization_id)
    rows = await list_widget_installations(session, organization_id=organization_id)
    return [widget_read(row) for row in rows]


@router.post(
    "/api/v1/organizations/{organization_id}/ai/widget-keys/{widget_id}/disable",
    response_model=WidgetInstallationRead,
)
async def post_disable_widget(
    organization_id: UUID,
    widget_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> WidgetInstallationRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        row = await disable_widget_installation(
            session,
            organization_id=organization_id,
            widget_id=widget_id,
            actor_user_id=identity.user.id,
        )
        await session.commit()
        await session.refresh(row)
        return widget_read(row)
    except AINotFound as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get(
    "/api/v1/organizations/{organization_id}/ai/conversations",
    response_model=list[AIConversationRead],
)
async def get_ai_conversations(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    status_filter: str | None = Query(
        default=None, alias="status", pattern="^(open|handed_off|resolved)$"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
) -> list[AIConversationRead]:
    await require_member(session, identity, organization_id)
    rows = await list_ai_conversations(
        session,
        organization_id=organization_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return [
        AIConversationRead(
            id=row.id,
            organization_id=row.organization_id,
            widget_id=row.widget_id,
            channel=row.channel,
            status=row.status,
            handoff_reason=row.handoff_reason,
            created_at=row.created_at,
            updated_at=row.updated_at,
            last_message_at=row.last_message_at,
            message_count=count,
        )
        for row, count in rows
    ]


@router.post(
    "/api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/messages",
    response_model=AIMessageRead,
    status_code=201,
)
async def post_ai_agent_reply(
    organization_id: UUID,
    conversation_id: UUID,
    payload: AIStaffReplyCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AIMessageRead:
    ensure_allowed_origin(request)
    membership = await require_member(session, identity, organization_id)
    if not can_write(membership.role):
        raise HTTPException(
            status_code=403, detail="Your organization role cannot reply to conversations."
        )
    try:
        row = await send_staff_reply(
            session,
            organization_id=organization_id,
            conversation_id=conversation_id,
            actor_user_id=identity.user.id,
            content=payload.message,
        )
        await session.commit()
        await session.refresh(row)
        return AIMessageRead.model_validate(row, from_attributes=True)
    except (AINotFound, AIConflict, AIConfigurationError) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get(
    "/api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/messages",
    response_model=list[AIMessageRead],
)
async def get_ai_conversation_messages(
    organization_id: UUID,
    conversation_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[AIMessageRead]:
    await require_member(session, identity, organization_id)
    try:
        rows = await list_conversation_messages(
            session, organization_id=organization_id, conversation_id=conversation_id
        )
        return [AIMessageRead.model_validate(row, from_attributes=True) for row in rows]
    except AINotFound as exc:
        raise map_ai_error(exc) from exc


async def change_conversation_status(
    organization_id: UUID,
    conversation_id: UUID,
    new_status: str,
    request: Request,
    identity: AuthenticatedIdentity,
    session: DatabaseSession,
) -> AIConversationRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=new_status != "open")
    row = await update_conversation_status(
        session,
        organization_id=organization_id,
        conversation_id=conversation_id,
        actor_user_id=identity.user.id,
        status_value=new_status,
    )
    await session.commit()
    await session.refresh(row)
    count = await session.scalar(
        select(func.count(AIMessage.id)).where(
            AIMessage.organization_id == organization_id,
            AIMessage.conversation_id == conversation_id,
        )
    )
    return AIConversationRead(
        id=row.id,
        organization_id=row.organization_id,
        widget_id=row.widget_id,
        channel=row.channel,
        status=row.status,
        handoff_reason=row.handoff_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
        last_message_at=row.last_message_at,
        message_count=int(count or 0),
    )


@router.post(
    "/api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/handoff",
    response_model=AIConversationRead,
)
async def post_conversation_handoff(
    organization_id: UUID,
    conversation_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AIConversationRead:
    try:
        return await change_conversation_status(
            organization_id, conversation_id, "handed_off", request, identity, session
        )
    except (AINotFound, AIConfigurationError) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.post(
    "/api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/resolve",
    response_model=AIConversationRead,
)
async def post_conversation_resolve(
    organization_id: UUID,
    conversation_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AIConversationRead:
    try:
        return await change_conversation_status(
            organization_id, conversation_id, "resolved", request, identity, session
        )
    except (AINotFound, AIConfigurationError) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get(
    "/api/v1/organizations/{organization_id}/ai/approvals",
    response_model=list[AIActionApprovalRead],
)
async def get_ai_approvals(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    status_filter: str | None = Query(
        default="pending", alias="status", pattern="^(pending|processing|executed|rejected|failed)$"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
) -> list[AIActionApprovalRead]:
    await require_member(session, identity, organization_id, admin=True)
    rows = await list_action_approvals(
        session,
        organization_id=organization_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return [AIActionApprovalRead.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/api/v1/organizations/{organization_id}/ai/approvals/{approval_id}/approve",
    response_model=AIActionApprovalRead,
)
async def post_approve_ai_action(
    organization_id: UUID,
    approval_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AIActionApprovalRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        row = await approve_action_approval(
            session,
            organization_id=organization_id,
            approval_id=approval_id,
            actor_user_id=identity.user.id,
        )
        return AIActionApprovalRead.model_validate(row, from_attributes=True)
    except (AINotFound, AIConflict, AIConfigurationError, AIQuotaError) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.post(
    "/api/v1/organizations/{organization_id}/ai/approvals/{approval_id}/reject",
    response_model=AIActionApprovalRead,
)
async def post_reject_ai_action(
    organization_id: UUID,
    approval_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
    payload: AIActionRejectRequest | None = Body(default=None),  # noqa: B008
) -> AIActionApprovalRead:
    ensure_allowed_origin(request)
    await require_member(session, identity, organization_id, admin=True)
    try:
        row = await reject_action_approval(
            session,
            organization_id=organization_id,
            approval_id=approval_id,
            actor_user_id=identity.user.id,
            reason=payload.reason if payload else None,
        )
        await session.commit()
        await session.refresh(row)
        return AIActionApprovalRead.model_validate(row, from_attributes=True)
    except (AINotFound, AIConflict) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


# Public API used by the M6 React/Vite widget. The visitor token is emitted once.
@router.post(
    "/api/v1/widget/{public_key}/sessions", response_model=WidgetSessionRead, status_code=201
)
async def post_widget_session(
    public_key: str,
    request: Request,
    session: DatabaseSession,
    x_widget_host_origin: str | None = Header(
        default=None, alias="X-Widget-Host-Origin", max_length=255
    ),
) -> WidgetSessionRead:
    if settings.ai_global_kill_switch:
        raise HTTPException(
            status_code=503,
            detail="AI support is temporarily disabled by the platform safety control",
        )
    try:
        widget = await get_widget_by_public_key(session, public_key)
        validate_widget_request_origin(request, widget.allowed_origins)
        client_ip = request.client.host if request.client else "unknown"
        conversation, visitor_token, settings_row = await create_widget_session(
            session,
            widget=widget,
            client_ip=client_ip,
        )
        return WidgetSessionRead(
            conversation_id=conversation.id,
            visitor_token=visitor_token,
            welcome_message=settings_row.welcome_message,
            assistant_name=settings_row.assistant_name,
        )
    except (AINotFound, AIOriginError, AIConfigurationError, AIQuotaError) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.post("/api/v1/widget/sessions/{conversation_id}/messages", response_model=WidgetMessageRead)
async def post_widget_message(
    conversation_id: UUID,
    payload: WidgetMessageCreate,
    request: Request,
    session: DatabaseSession,
    x_widget_session: str = Header(alias="X-Widget-Session", min_length=20, max_length=120),
    x_widget_host_origin: str | None = Header(
        default=None, alias="X-Widget-Host-Origin", max_length=255
    ),
) -> WidgetMessageRead:
    if settings.ai_global_kill_switch:
        raise HTTPException(
            status_code=503,
            detail="AI support is temporarily disabled by the platform safety control",
        )
    try:
        conversation, widget = await get_widget_conversation(
            session,
            conversation_id=conversation_id,
            visitor_token=x_widget_session,
        )
        validate_widget_request_origin(request, widget.allowed_origins)
        client_ip = request.client.host if request.client else "unknown"
        message, conversation, duplicate = await send_widget_message(
            session,
            conversation_id=conversation_id,
            visitor_token=x_widget_session,
            client_message_id=payload.client_message_id,
            content=payload.message,
            client_ip=client_ip,
        )
        return WidgetMessageRead(
            message_id=message.id,
            conversation_id=conversation.id,
            role=message.role,
            content=message.content,
            citations=message.citations_json,
            conversation_status=conversation.status,
            handed_off=conversation.status == "handed_off",
            duplicate=duplicate,
        )
    except (
        AINotFound,
        AIAuthenticationError,
        AIOriginError,
        AIConfigurationError,
        AIConflict,
        AIQuotaError,
    ) as exc:
        await session.rollback()
        raise map_ai_error(exc) from exc


@router.get("/api/v1/widget/sessions/{conversation_id}/messages", response_model=WidgetHistoryRead)
async def get_widget_messages(
    conversation_id: UUID,
    request: Request,
    session: DatabaseSession,
    x_widget_session: str = Header(alias="X-Widget-Session", min_length=20, max_length=120),
    x_widget_host_origin: str | None = Header(
        default=None, alias="X-Widget-Host-Origin", max_length=255
    ),
) -> WidgetHistoryRead:
    try:
        conversation, widget = await get_widget_conversation(
            session,
            conversation_id=conversation_id,
            visitor_token=x_widget_session,
        )
        validate_widget_request_origin(request, widget.allowed_origins)
        _conversation, rows = await get_widget_history(
            session,
            conversation_id=conversation_id,
            visitor_token=x_widget_session,
        )
        return WidgetHistoryRead(
            conversation_id=conversation.id,
            conversation_status=conversation.status,
            messages=[
                WidgetMessageRead(
                    message_id=row.id,
                    conversation_id=conversation.id,
                    role=row.role,
                    content=row.content,
                    citations=row.citations_json,
                    conversation_status=conversation.status,
                    handed_off=conversation.status == "handed_off",
                )
                for row in rows
            ],
        )
    except (AINotFound, AIAuthenticationError, AIOriginError) as exc:
        raise map_ai_error(exc) from exc


@router.post("/api/v1/widget/sessions/{conversation_id}/messages/stream")
async def post_widget_message_stream(
    conversation_id: UUID,
    payload: WidgetMessageCreate,
    request: Request,
    x_widget_session: str = Header(alias="X-Widget-Session", min_length=20, max_length=120),
    x_widget_host_origin: str | None = Header(
        default=None, alias="X-Widget-Host-Origin", max_length=255
    ),
) -> StreamingResponse:
    """Stream assistant deltas over SSE while persisting one authoritative reply.

    A request is authenticated before response headers are sent. The background
    task owns a dedicated database session so a browser disconnect does not
    interrupt persistence of a customer message or the final assistant answer.
    """
    if settings.ai_global_kill_switch:
        raise HTTPException(
            status_code=503,
            detail="AI support is temporarily disabled by the platform safety control",
        )
    async with SessionLocal() as validation_session:
        try:
            conversation, widget = await get_widget_conversation(
                validation_session,
                conversation_id=conversation_id,
                visitor_token=x_widget_session,
            )
            validate_widget_request_origin(request, widget.allowed_origins)
            client_ip = request.client.host if request.client else "unknown"
        except (AINotFound, AIAuthenticationError, AIOriginError) as exc:
            raise map_ai_error(exc) from exc

    queue: asyncio.Queue[tuple[str, dict[str, object]]] = asyncio.Queue()
    client_connected = True

    async def publish(event_name: str, data: dict[str, object]) -> None:
        if client_connected:
            queue.put_nowait((event_name, data))

    async def on_delta(value: str, replace: bool) -> None:
        await publish("replace" if replace else "delta", {"content" if replace else "delta": value})

    async def run_message() -> None:
        try:
            async with SessionLocal() as worker_session:
                message, updated_conversation, duplicate = await send_widget_message(
                    worker_session,
                    conversation_id=conversation_id,
                    visitor_token=x_widget_session,
                    client_message_id=payload.client_message_id,
                    content=payload.message,
                    client_ip=client_ip,
                    on_delta=on_delta,
                )
                if duplicate:
                    await publish("replace", {"content": message.content})
                await publish(
                    "done",
                    {
                        "message_id": str(message.id),
                        "conversation_id": str(updated_conversation.id),
                        "citations": message.citations_json,
                        "conversation_status": updated_conversation.status,
                        "handed_off": updated_conversation.status == "handed_off",
                        "duplicate": duplicate,
                    },
                )
        except Exception as exc:
            # Never serialize exception text or upstream response bodies to a visitor.
            if isinstance(exc, AIQuotaError):
                public_message = str(exc)
            elif isinstance(exc, AIConflict):
                public_message = str(exc)
            elif isinstance(exc, (AIAuthenticationError, AINotFound, AIOriginError)):
                public_message = (
                    "This chat session is no longer available. Start a new conversation."
                )
            else:
                public_message = (
                    "The assistant could not complete this reply. Please try again "
                    "or ask for human support."
                )
            await publish("error", {"message": public_message})

    async def event_stream() -> AsyncIterator[str]:
        nonlocal client_connected
        task = asyncio.create_task(run_message())
        task.add_done_callback(
            lambda completed: completed.exception() if not completed.cancelled() else None
        )
        yield (
            "event: start\ndata: " + json.dumps({"conversation_id": str(conversation_id)}) + "\n\n"
        )
        try:
            while True:
                try:
                    event_name, data = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield (
                    f"event: {event_name}\ndata: "
                    f"{json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"
                )
                if event_name in {"done", "error"}:
                    break
            await task
        finally:
            # A disconnected browser stops receiving deltas; the worker continues
            # to persist its final response using its independent DB session.
            client_connected = False

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
