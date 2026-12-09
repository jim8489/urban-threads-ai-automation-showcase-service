"""M7 organization-scoped Console operations and support inbox extensions."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, select

from app.api.dependencies import (
    AuthenticatedIdentity,
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.modules.ai_models import AIActionApproval, AIConversation, KnowledgeDocument
from app.modules.ai_service import list_support_handoff_tickets
from app.modules.audit_service import record_audit_event
from app.modules.identity_models import OrganizationMembership, User
from app.modules.integration_models import IntegrationConnection, WebhookDelivery
from app.modules.m7_models import ConversationAssignment, ConversationPrivateNote
from app.modules.m7_schemas import (
    ConsoleMemberRead,
    ConsoleSummaryRead,
    ConversationAssignmentRead,
    ConversationAssignmentUpdate,
    ConversationPrivateNoteCreate,
    ConversationPrivateNoteRead,
    SupportHandoffTicketRead,
)
from app.modules.membership_service import can_read, can_write, get_active_membership

router = APIRouter(prefix="/api/v1", tags=["console operations"])


def _origin_allowed(request: Request) -> None:
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


async def _membership(
    session: DatabaseSession,
    identity: AuthenticatedIdentity,
    organization_id: UUID,
    *,
    write: bool = False,
) -> OrganizationMembership:
    member = await get_active_membership(session, identity.user.id, organization_id)
    if member is None or not can_read(member.role):
        raise HTTPException(status_code=404, detail="Organization not found")
    if write and not can_write(member.role):
        raise HTTPException(
            status_code=403, detail="Your organization role cannot modify support operations"
        )
    return member


async def _conversation(
    session: DatabaseSession, organization_id: UUID, conversation_id: UUID
) -> AIConversation:
    row = await session.scalar(
        select(AIConversation).where(
            AIConversation.id == conversation_id,
            AIConversation.organization_id == organization_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return row


@router.get("/organizations/{organization_id}/console/summary", response_model=ConsoleSummaryRead)
async def get_console_summary(
    organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> ConsoleSummaryRead:
    await _membership(session, identity, organization_id)
    total = int(
        await session.scalar(
            select(func.count(AIConversation.id)).where(
                AIConversation.organization_id == organization_id
            )
        )
        or 0
    )
    opened = int(
        await session.scalar(
            select(func.count(AIConversation.id)).where(
                AIConversation.organization_id == organization_id, AIConversation.status == "open"
            )
        )
        or 0
    )
    handed = int(
        await session.scalar(
            select(func.count(AIConversation.id)).where(
                AIConversation.organization_id == organization_id,
                AIConversation.status == "handed_off",
            )
        )
        or 0
    )
    knowledge = int(
        await session.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.organization_id == organization_id
            )
        )
        or 0
    )
    integrations = int(
        await session.scalar(
            select(func.count(IntegrationConnection.id)).where(
                IntegrationConnection.organization_id == organization_id,
                IntegrationConnection.status != "disabled",
            )
        )
        or 0
    )
    connected = int(
        await session.scalar(
            select(func.count(IntegrationConnection.id)).where(
                IntegrationConnection.organization_id == organization_id,
                IntegrationConnection.status == "connected",
            )
        )
        or 0
    )
    pending = int(
        await session.scalar(
            select(func.count(AIActionApproval.id)).where(
                AIActionApproval.organization_id == organization_id,
                AIActionApproval.status == "pending",
            )
        )
        or 0
    )
    failed = int(
        await session.scalar(
            select(func.count(WebhookDelivery.id)).where(
                WebhookDelivery.organization_id == organization_id,
                WebhookDelivery.status == "dead_letter",
            )
        )
        or 0
    )
    return ConsoleSummaryRead(
        organization_id=organization_id,
        conversations_total=total,
        conversations_open=opened,
        conversations_handed_off=handed,
        knowledge_sources=knowledge,
        integrations_total=integrations,
        integrations_connected=connected,
        pending_approvals=pending,
        failed_webhook_deliveries=failed,
        generated_at=datetime.now(UTC),
    )


@router.get(
    "/organizations/{organization_id}/console/members", response_model=list[ConsoleMemberRead]
)
async def list_console_members(
    organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> list[ConsoleMemberRead]:
    await _membership(session, identity, organization_id)
    result = await session.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.status == "active",
        )
        .order_by(User.display_name, User.email)
    )
    return [
        ConsoleMemberRead(
            membership_id=membership.id,
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=membership.role,
            status=membership.status,
        )
        for membership, user in result.all()
    ]


@router.get(
    "/organizations/{organization_id}/ai/conversations/{conversation_id}/assignment",
    response_model=ConversationAssignmentRead | None,
)
async def get_conversation_assignment(
    organization_id: UUID,
    conversation_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> ConversationAssignmentRead | None:
    await _membership(session, identity, organization_id)
    await _conversation(session, organization_id, conversation_id)
    row = await session.scalar(
        select(ConversationAssignment).where(
            ConversationAssignment.organization_id == organization_id,
            ConversationAssignment.conversation_id == conversation_id,
        )
    )
    return ConversationAssignmentRead.model_validate(row) if row else None


@router.put(
    "/organizations/{organization_id}/ai/conversations/{conversation_id}/assignment",
    response_model=ConversationAssignmentRead,
)
async def put_conversation_assignment(
    organization_id: UUID,
    conversation_id: UUID,
    payload: ConversationAssignmentUpdate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> ConversationAssignmentRead:
    _origin_allowed(request)
    await _membership(session, identity, organization_id, write=True)
    await _conversation(session, organization_id, conversation_id)
    target_membership = await session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == payload.assignee_user_id,
            OrganizationMembership.status == "active",
        )
    )
    if target_membership is None or target_membership.role not in {
        "owner",
        "admin",
        "manager",
        "agent",
    }:
        raise HTTPException(
            status_code=422,
            detail="The selected assignee is not an active support-capable organization member",
        )
    row = await session.scalar(
        select(ConversationAssignment)
        .where(
            ConversationAssignment.organization_id == organization_id,
            ConversationAssignment.conversation_id == conversation_id,
        )
        .with_for_update()
    )
    if row is None:
        row = ConversationAssignment(
            organization_id=organization_id,
            conversation_id=conversation_id,
            assigned_user_id=payload.assignee_user_id,
            assigned_by_user_id=identity.user.id,
        )
        session.add(row)
    else:
        row.assigned_user_id = payload.assignee_user_id
        row.assigned_by_user_id = identity.user.id
    record_audit_event(
        session,
        action="conversation.assigned",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="ai_conversation",
        resource_id=str(conversation_id),
        details={"assignee_user_id": str(payload.assignee_user_id)},
    )
    await session.commit()
    await session.refresh(row)
    return ConversationAssignmentRead.model_validate(row)


@router.delete(
    "/organizations/{organization_id}/ai/conversations/{conversation_id}/assignment",
    status_code=204,
)
async def delete_conversation_assignment(
    organization_id: UUID,
    conversation_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> Response:
    _origin_allowed(request)
    await _membership(session, identity, organization_id, write=True)
    await _conversation(session, organization_id, conversation_id)
    row = await session.scalar(
        select(ConversationAssignment)
        .where(
            ConversationAssignment.organization_id == organization_id,
            ConversationAssignment.conversation_id == conversation_id,
        )
        .with_for_update()
    )
    if row is not None:
        await session.delete(row)
        record_audit_event(
            session,
            action="conversation.unassigned",
            actor_user_id=identity.user.id,
            organization_id=organization_id,
            resource_type="ai_conversation",
            resource_id=str(conversation_id),
        )
        await session.commit()
    return Response(status_code=204)


@router.get(
    "/organizations/{organization_id}/ai/conversations/{conversation_id}/private-notes",
    response_model=list[ConversationPrivateNoteRead],
)
async def list_conversation_private_notes(
    organization_id: UUID,
    conversation_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[ConversationPrivateNoteRead]:
    await _membership(session, identity, organization_id)
    await _conversation(session, organization_id, conversation_id)
    rows = await session.scalars(
        select(ConversationPrivateNote)
        .where(
            ConversationPrivateNote.organization_id == organization_id,
            ConversationPrivateNote.conversation_id == conversation_id,
        )
        .order_by(ConversationPrivateNote.created_at.desc())
        .limit(limit)
    )
    return [ConversationPrivateNoteRead.model_validate(row) for row in rows.all()]


@router.post(
    "/organizations/{organization_id}/ai/conversations/{conversation_id}/private-notes",
    response_model=ConversationPrivateNoteRead,
    status_code=201,
)
async def create_conversation_private_note(
    organization_id: UUID,
    conversation_id: UUID,
    payload: ConversationPrivateNoteCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> ConversationPrivateNoteRead:
    _origin_allowed(request)
    await _membership(session, identity, organization_id, write=True)
    await _conversation(session, organization_id, conversation_id)
    row = ConversationPrivateNote(
        organization_id=organization_id,
        conversation_id=conversation_id,
        author_user_id=identity.user.id,
        body=payload.body,
    )
    session.add(row)
    await session.flush()
    record_audit_event(
        session,
        action="conversation.private_note.created",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="ai_conversation",
        resource_id=str(conversation_id),
        details={"note_id": str(row.id)},
    )
    await session.commit()
    await session.refresh(row)
    return ConversationPrivateNoteRead.model_validate(row)


@router.get(
    "/organizations/{organization_id}/ai/handoff-tickets",
    response_model=list[SupportHandoffTicketRead],
)
async def get_support_handoff_tickets(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    status_filter: str | None = Query(
        default=None,
        alias="status",
        pattern="^(open|resolved)$",
    ),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10000),
) -> list[SupportHandoffTicketRead]:
    await _membership(session, identity, organization_id)
    rows = await list_support_handoff_tickets(
        session,
        organization_id=organization_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return [SupportHandoffTicketRead.model_validate(row) for row in rows]
