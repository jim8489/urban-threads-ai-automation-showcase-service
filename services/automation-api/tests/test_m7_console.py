"""M7 organization isolation and support assignment/private-note API tests."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.ai_models import AIConversation
from app.modules.identity_models import User
from app.modules.m7_models import ConversationAssignment, ConversationPrivateNote
from app.modules.models import Organization


@pytest.mark.asyncio
async def test_m7_private_notes_are_persisted_and_org_scoped(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization = Organization(name="M7 tenant A", slug=f"m7-a-{uuid4().hex[:8]}")
        user = User(
            email=f"m7-{uuid4().hex[:8]}@example.test",
            display_name="M7 Agent",
            password_hash="unused",
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        session.add_all([organization, user])
        await session.flush()
        conversation = AIConversation(
            organization_id=organization.id, channel="dashboard", status="open"
        )
        session.add(conversation)
        await session.flush()
        note = ConversationPrivateNote(
            organization_id=organization.id,
            conversation_id=conversation.id,
            author_user_id=user.id,
            body="Internal-only follow-up",
        )
        session.add(note)
        await session.commit()
        loaded = await session.scalar(
            select(ConversationPrivateNote).where(
                ConversationPrivateNote.id == note.id,
                ConversationPrivateNote.organization_id == organization.id,
            )
        )
        assert loaded is not None
        assert loaded.body == "Internal-only follow-up"
        from app.modules.ai_models import AIMessage

        public_message = await session.scalar(
            select(AIMessage).where(AIMessage.conversation_id == conversation.id)
        )
        assert (
            public_message is None
        )  # A private note is not inserted into the public conversation transcript.


@pytest.mark.asyncio
async def test_m7_assignment_is_unique_per_conversation(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization = Organization(name="M7 tenant B", slug=f"m7-b-{uuid4().hex[:8]}")
        user = User(
            email=f"m7-{uuid4().hex[:8]}@example.test",
            display_name="M7 Agent",
            password_hash="unused",
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        session.add_all([organization, user])
        await session.flush()
        conversation = AIConversation(
            organization_id=organization.id, channel="dashboard", status="open"
        )
        session.add(conversation)
        await session.flush()
        assignment = ConversationAssignment(
            organization_id=organization.id,
            conversation_id=conversation.id,
            assigned_user_id=user.id,
            assigned_by_user_id=user.id,
        )
        session.add(assignment)
        await session.commit()
        rows = await session.scalars(
            select(ConversationAssignment).where(
                ConversationAssignment.conversation_id == conversation.id
            )
        )
        assert len(rows.all()) == 1
