
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_urban_threads_client
from app.db.session import get_db_session
from app.modules.integration_schemas import (
    IntegrationStatus,
    UrbanThreadsProductPage,
)
from app.modules.models import Conversation, Message, Organization
from app.modules.urban_threads_client import (
    UpstreamContractError,
    UrbanThreadsClient,
)

router = APIRouter(prefix="/api/v1", tags=["platform"])

DatabaseSession = Annotated[AsyncSession, Depends(get_db_session)]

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
    role: str = Field(pattern="^(user|assistant|system)$")
    content: str = Field(min_length=1, max_length=12000)


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    content: str


# ---------------------------------------------------------------------------
# Organization endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/organizations",
    response_model=OrganizationRead,
    status_code=201,
)
async def create_organization(
    payload: OrganizationCreate,
    session: DatabaseSession,
) -> Organization:
    existing = await session.scalar(
        select(Organization).where(
            Organization.slug == payload.slug
        )
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail="Organization slug already exists",
        )

    organization = Organization(
        name=payload.name,
        slug=payload.slug,
    )

    session.add(organization)
    await session.commit()
    await session.refresh(organization)

    return organization


@router.get(
    "/organizations",
    response_model=list[OrganizationRead],
)
async def list_organizations(
    session: DatabaseSession,
) -> list[Organization]:
    result = await session.scalars(
        select(Organization).order_by(
            Organization.created_at.desc()
        )
    )

    return list(result.all())


# ---------------------------------------------------------------------------
# Conversation endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/conversations",
    response_model=ConversationRead,
    status_code=201,
)
async def create_conversation(
    payload: ConversationCreate,
    session: DatabaseSession,
) -> Conversation:
    organization = await session.get(
        Organization,
        payload.organization_id,
    )

    if organization is None:
        raise HTTPException(
            status_code=404,
            detail="Organization not found",
        )

    conversation = Conversation(
        organization_id=payload.organization_id,
        channel=payload.channel,
        visitor_reference=payload.visitor_reference,
    )

    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)

    return conversation


# ---------------------------------------------------------------------------
# Message endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageRead,
    status_code=201,
)
async def add_message(
    conversation_id: UUID,
    payload: MessageCreate,
    session: DatabaseSession,
) -> Message:
    conversation = await session.get(
        Conversation,
        conversation_id,
    )

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found",
        )

    message = Message(
        conversation_id=conversation_id,
        role=payload.role,
        content=payload.content,
    )

    session.add(message)
    await session.commit()
    await session.refresh(message)

    return message


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[MessageRead],
)
async def list_messages(
    conversation_id: UUID,
    session: DatabaseSession,
) -> list[Message]:
    conversation = await session.get(
        Conversation,
        conversation_id,
    )

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found",
        )

    result = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )

    return list(result.all())
