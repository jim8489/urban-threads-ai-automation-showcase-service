# Regression tests for the M7 human-handover ticket lifecycle.

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.ai_models import AIConversation, AIMessage
from app.modules.ai_service import (
    create_widget_installation,
    create_widget_session,
    list_support_handoff_tickets,
    send_widget_message,
    update_conversation_status,
)
from app.modules.billing_models import PlanEntitlement, PlanPrice, SubscriptionPlan
from app.modules.billing_service import create_trial_subscription
from app.modules.identity_models import User
from app.modules.m7_models import SupportHandoffTicket
from app.modules.models import Organization


async def create_handoff_identity(
    session: AsyncSession,
    slug: str,
) -> tuple[Organization, User]:
    suffix = uuid4().hex[:8]
    organization = Organization(
        name=f"Handoff {slug}",
        slug=f"handoff-{slug}-{suffix}",
    )
    user = User(
        email=f"handoff-{slug}-{suffix}@example.test",
        display_name="Handoff Test Owner",
        password_hash="unused",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    plan = SubscriptionPlan(
        code=f"handoff-plan-{slug}-{suffix}",
        name="Handoff Test Plan",
        is_active=True,
        is_public=True,
        trial_days=14,
        sort_order=1,
    )
    plan.prices.append(
        PlanPrice(
            currency="USD",
            billing_interval="monthly",
            unit_amount_minor=1000,
            version=1,
            is_active=True,
        )
    )
    entitlements = {
        "integrations": 5,
        "monthly_conversations": 1000,
        "monthly_ai_messages": 3000,
        "monthly_automation_runs": 250,
        "ai_customer_support": True,
        "knowledge_assistant": True,
    }
    plan.entitlements.extend(
        [
            PlanEntitlement(entitlement_key=key, value_json=value)
            for key, value in entitlements.items()
        ]
    )
    session.add_all([organization, user, plan])
    await session.flush()
    await create_trial_subscription(
        session,
        organization_id=organization.id,
        user_id=user.id,
        plan_code=plan.code,
        currency="USD",
        billing_interval="monthly",
    )
    await session.flush()
    return organization, user


@pytest.mark.asyncio
async def test_customer_widget_handoff_creates_one_ticket_for_duplicate_message(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user = await create_handoff_identity(session, "widget")
        widget, _public_key = await create_widget_installation(
            session,
            organization_id=organization.id,
            actor_user_id=user.id,
            name="Handoff test storefront",
            allowed_origins=[
                "http://localhost:3001",
                "http://localhost:5173",
            ],
        )
        conversation, visitor_token, _settings = await create_widget_session(
            session,
            widget=widget,
            client_ip="127.0.0.1",
        )
        message_id = uuid4()
        customer_text = "Please connect me with a human agent."

        reply, changed_conversation, duplicate = await send_widget_message(
            session,
            conversation_id=conversation.id,
            visitor_token=visitor_token,
            client_message_id=message_id,
            content=customer_text,
            client_ip="127.0.0.1",
        )

        assert duplicate is False
        assert changed_conversation.status == "handed_off"
        assert reply.intent == "handoff"

        source_message = await session.scalar(
            select(AIMessage).where(
                AIMessage.conversation_id == conversation.id,
                AIMessage.client_message_id == message_id,
                AIMessage.role == "user",
            )
        )
        ticket = await session.scalar(
            select(SupportHandoffTicket).where(
                SupportHandoffTicket.organization_id == organization.id,
                SupportHandoffTicket.conversation_id == conversation.id,
            )
        )
        assert source_message is not None
        assert ticket is not None
        assert ticket.status == "open"
        assert ticket.reason == "customer_requested_human"
        assert ticket.created_from_message_id == source_message.id

        retry_reply, _same_conversation, duplicate = await send_widget_message(
            session,
            conversation_id=conversation.id,
            visitor_token=visitor_token,
            client_message_id=message_id,
            content=customer_text,
            client_ip="127.0.0.1",
        )
        assert duplicate is True
        assert retry_reply.id == reply.id

        count = await session.scalar(
            select(func.count(SupportHandoffTicket.id)).where(
                SupportHandoffTicket.organization_id == organization.id,
                SupportHandoffTicket.conversation_id == conversation.id,
            )
        )
        assert count == 1


@pytest.mark.asyncio
async def test_staff_handoff_ticket_is_tenant_scoped_and_reopens_after_resolution(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization_a, user_a = await create_handoff_identity(session, "tenant-a")
        organization_b, user_b = await create_handoff_identity(session, "tenant-b")
        conversation_a = AIConversation(
            organization_id=organization_a.id,
            channel="dashboard",
            status="open",
        )
        conversation_b = AIConversation(
            organization_id=organization_b.id,
            channel="dashboard",
            status="open",
        )
        session.add_all([conversation_a, conversation_b])
        await session.flush()

        await update_conversation_status(
            session,
            organization_id=organization_a.id,
            conversation_id=conversation_a.id,
            actor_user_id=user_a.id,
            status_value="handed_off",
        )
        await update_conversation_status(
            session,
            organization_id=organization_b.id,
            conversation_id=conversation_b.id,
            actor_user_id=user_b.id,
            status_value="handed_off",
        )
        await session.commit()

        tickets_a = await list_support_handoff_tickets(
            session,
            organization_id=organization_a.id,
        )
        assert len(tickets_a) == 1
        ticket_id = tickets_a[0].id
        assert tickets_a[0].conversation_id == conversation_a.id
        assert tickets_a[0].reason == "staff_handoff"

        await update_conversation_status(
            session,
            organization_id=organization_a.id,
            conversation_id=conversation_a.id,
            actor_user_id=user_a.id,
            status_value="resolved",
        )
        await session.commit()
        await session.refresh(tickets_a[0])
        assert tickets_a[0].status == "resolved"
        assert tickets_a[0].resolved_at is not None

        await update_conversation_status(
            session,
            organization_id=organization_a.id,
            conversation_id=conversation_a.id,
            actor_user_id=user_a.id,
            status_value="handed_off",
        )
        await session.commit()
        reopened = await session.scalar(
            select(SupportHandoffTicket).where(
                SupportHandoffTicket.id == ticket_id,
                SupportHandoffTicket.organization_id == organization_a.id,
            )
        )
        assert reopened is not None
        assert reopened.status == "open"
        assert reopened.resolved_at is None

        tickets_b = await list_support_handoff_tickets(
            session,
            organization_id=organization_b.id,
        )
        assert len(tickets_b) == 1
        assert tickets_b[0].conversation_id == conversation_b.id
        assert all(row.organization_id == organization_b.id for row in tickets_b)
