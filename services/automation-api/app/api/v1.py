
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import (
    AuthenticatedIdentity,
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
    get_urban_threads_client,
)
from app.modules.audit_service import record_audit_event
from app.modules.identity_models import OrganizationMembership
from app.modules.integration_schemas import (
    IntegrationStatus,
    UrbanThreadsProductPage,
)
from app.modules.membership_service import (
    can_read,
    can_write,
    get_active_membership,
)
from app.modules.models import Conversation, Message, Organization
from app.modules.urban_threads_client import (
    UpstreamContractError,
    UrbanThreadsClient,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["platform"],
)

UrbanThreadsClientDependency = Annotated[
    UrbanThreadsClient,
    Depends(get_urban_threads_client),
]


# ---------------------------------------------------------------------------
# Urban Threads integration
# ---------------------------------------------------------------------------


@router.get(
    "/integrations/urban-threads/products",
    response_model=UrbanThreadsProductPage,
    summary="Browse Urban Threads public catalog",
    tags=["integrations"],
)
async def list_urban_threads_products(
    client: UrbanThreadsClientDependency,
    search: str | None = Query(default=None, min_length=1, max_length=120),
) -> UrbanThreadsProductPage:
    """Read the business catalog through Django's public API."""

    try:
        return await client.list_public_products(search=search)

    except UpstreamContractError as exc:
        raise HTTPException(
            status_code=502,
            detail="Urban Threads returned an invalid catalog response",
        ) from exc

    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail="Urban Threads catalog timed out",
        ) from exc

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="Urban Threads catalog is unavailable",
        ) from exc


@router.get(
    "/integrations/urban-threads/status",
    response_model=IntegrationStatus,
    summary="Check Urban Threads integration readiness",
    tags=["integrations"],
)
async def urban_threads_integration_status(
    client: UrbanThreadsClientDependency,
) -> IntegrationStatus:
    """Check whether the Urban Threads Business API is ready."""

    try:
        await client.check_readiness()

    except UpstreamContractError as exc:
        raise HTTPException(
            status_code=502,
            detail="Urban Threads returned an invalid readiness response",
        ) from exc

    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail="Urban Threads readiness check timed out",
        ) from exc

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="Urban Threads Business API is unavailable",
        ) from exc

    return IntegrationStatus(
        status="connected",
        service="urban-threads-business-api",
    )


# ---------------------------------------------------------------------------
# Organization schemas
# ---------------------------------------------------------------------------


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        max_length=80,
    )


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str


# ---------------------------------------------------------------------------
# Conversation schemas
# ---------------------------------------------------------------------------


class ConversationCreate(BaseModel):
    organization_id: UUID
    channel: str = Field(default="web", max_length=40)
    visitor_reference: str | None = Field(
        default=None,
        max_length=120,
    )


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    channel: str
    status: str


# ---------------------------------------------------------------------------
# Message schemas
# ---------------------------------------------------------------------------


class MessageCreate(BaseModel):
    # Public callers may submit user messages only.
    # Assistant/system messages belong to trusted backend workflows.
    role: Literal["user"] = "user"
    content: str = Field(min_length=1, max_length=12000)


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    content: str


# ---------------------------------------------------------------------------
# Shared authorization helper
# ---------------------------------------------------------------------------


async def require_conversation_access(
    session: DatabaseSession,
    identity: AuthenticatedIdentity,
    conversation_id: UUID,
    *,
    write: bool,
) -> Conversation:
    """Find a conversation only when the caller belongs to its organization."""

    conversation = await session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
        )
    )

    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    membership = await get_active_membership(
        session,
        identity.user.id,
        conversation.organization_id,
    )

    if membership is None or not can_read(membership.role):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    if write and not can_write(membership.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organization role cannot modify conversations",
        )

    return conversation


# ---------------------------------------------------------------------------
# Organization endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/organizations",
    response_model=OrganizationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_organization(
    payload: OrganizationCreate,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> Organization:
    """Create another organization owned by the authenticated user."""

    existing = await session.scalar(
        select(Organization).where(
            Organization.slug == payload.slug,
        )
    )

    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization slug already exists",
        )

    organization = Organization(
        name=payload.name,
        slug=payload.slug,
    )

    session.add(organization)

    try:
        await session.flush()

        membership = OrganizationMembership(
            organization_id=organization.id,
            user_id=identity.user.id,
            role="owner",
            status="active",
        )

        session.add(membership)

        record_audit_event(
            session,
            action="organization.created",
            actor_user_id=identity.user.id,
            organization_id=organization.id,
            resource_type="organization",
            resource_id=str(organization.id),
        )

        await session.commit()
        await session.refresh(organization)

    except IntegrityError as exc:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization slug already exists",
        ) from exc

    return organization


@router.get(
    "/organizations",
    response_model=list[OrganizationRead],
)
async def list_organizations(
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[Organization]:
    """Return only organizations where the caller has active membership."""

    result = await session.scalars(
        select(Organization)
        .join(
            OrganizationMembership,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(
            OrganizationMembership.user_id == identity.user.id,
            OrganizationMembership.status == "active",
        )
        .order_by(Organization.created_at.desc())
    )

    return list(result.all())


# ---------------------------------------------------------------------------
# Conversation endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    payload: ConversationCreate,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> Conversation:
    """Create a conversation only inside an organization the caller belongs to."""

    membership = await get_active_membership(
        session,
        identity.user.id,
        payload.organization_id,
    )

    if membership is None or not can_write(membership.role):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    organization = await session.get(
        Organization,
        payload.organization_id,
    )

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    conversation = Conversation(
        organization_id=payload.organization_id,
        channel=payload.channel,
        visitor_reference=payload.visitor_reference,
    )

    session.add(conversation)
    await session.flush()

    record_audit_event(
        session,
        action="conversation.created",
        actor_user_id=identity.user.id,
        organization_id=organization.id,
        resource_type="conversation",
        resource_id=str(conversation.id),
    )

    await session.commit()
    await session.refresh(conversation)

    return conversation


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_message(
    conversation_id: UUID,
    payload: MessageCreate,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> Message:
    """Add a user message to an authorized conversation."""

    conversation = await require_conversation_access(
        session,
        identity,
        conversation_id,
        write=True,
    )

    message = Message(
        conversation_id=conversation.id,
        role=payload.role,
        content=payload.content,
    )

    session.add(message)
    await session.flush()

    record_audit_event(
        session,
        action="conversation.message.created",
        actor_user_id=identity.user.id,
        organization_id=conversation.organization_id,
        resource_type="message",
        resource_id=str(message.id),
    )

    await session.commit()
    await session.refresh(message)

    return message


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[MessageRead],
)
async def list_messages(
    conversation_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
) -> list[Message]:
    """Read messages only when the user belongs to the conversation's tenant."""

    conversation = await require_conversation_access(
        session,
        identity,
        conversation_id,
        write=False,
    )

    result = await session.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
        )
        .order_by(Message.created_at)
    )

    return list(result.all())
