"""M5 AI tenancy, retrieval, widget, provider and action-control tests."""
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.main import app
from app.modules.ai_models import (
    AIActionApproval, AIConversation, AIMessage, KnowledgeDocument,
)
from app.modules.ai_provider import AIChatProvider, AIProviderError
from app.modules.ai_retrieval import retrieve_knowledge
from app.modules.ai_service import (
    AIAuthenticationError, AIOriginError, create_knowledge_document,
    create_widget_installation, create_widget_session, get_widget_conversation,
    _classify_intent, _extract_product_search_query,
    hash_token, normalize_allowed_origins, normalize_origin,
    send_widget_message, split_knowledge, validate_widget_origin,
)
from app.modules.billing_models import PlanEntitlement, PlanPrice, SubscriptionPlan
from app.modules.billing_service import create_trial_subscription
from app.modules.connector_schemas import NormalizedCustomer, NormalizedOrder
from app.modules.connectors.base import ConnectorError
from app.modules.identity_models import User
from app.modules.models import Organization


async def create_identity(session: AsyncSession, slug: str) -> tuple[Organization, User]:
    organization = Organization(name=f"AI {slug}", slug=f"ai-{slug}")
    user = User(
        email=f"{slug}@example.test", display_name="AI Owner",
        password_hash="not-used", is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    plan = SubscriptionPlan(
        code=f"ai-plan-{slug}", name="AI Test Plan", is_active=True,
        is_public=True, trial_days=14, sort_order=1,
    )
    plan.prices.append(PlanPrice(
        currency="USD", billing_interval="monthly", unit_amount_minor=1000,
        version=1, is_active=True,
    ))
    entitlements = {
        "integrations": 5,
        "monthly_conversations": 1000,
        "monthly_ai_messages": 3000,
        "monthly_automation_runs": 250,
        "ai_customer_support": True,
        "knowledge_assistant": True,
    }
    plan.entitlements.extend([
        PlanEntitlement(entitlement_key=key, value_json=value)
        for key, value in entitlements.items()
    ])
    session.add_all([organization, user, plan])
    await session.flush()
    await create_trial_subscription(
        session, organization_id=organization.id, user_id=user.id,
        plan_code=plan.code, currency="USD", billing_interval="monthly",
    )
    await session.flush()
    return organization, user


def test_origin_validation_normalizes_exact_origins() -> None:
    assert normalize_origin("HTTPS://Shop.Example.com:443/") == "https://shop.example.com"
    assert normalize_allowed_origins([
        "https://shop.example.com", "https://shop.example.com/",
    ]) == ["https://shop.example.com"]
    with pytest.raises(AIOriginError):
        normalize_origin("https://shop.example.com/path")
    with pytest.raises(AIOriginError):
        normalize_origin("https://user:pass@shop.example.com")
    with pytest.raises(AIOriginError):
        validate_widget_origin("https://evil.example", ["https://shop.example.com"])


def test_knowledge_chunking_has_overlap_and_no_empty_segments() -> None:
    content = ("Shipping and returns policy details. " * 100).strip()
    chunks = split_knowledge(content, chunk_size=400, overlap=60)
    assert len(chunks) > 2
    assert all(chunk.strip() for chunk in chunks)
    assert chunks[0][-30:] in chunks[1]


@pytest.mark.asyncio
async def test_knowledge_retrieval_is_tenant_scoped(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization_a, user_a = await create_identity(session, "knowledge-a")
        organization_b, user_b = await create_identity(session, "knowledge-b")
        await create_knowledge_document(
            session, organization_id=organization_a.id, actor_user_id=user_a.id,
            title="Return policy", content="Returns are accepted within fourteen days with an unused item and receipt.",
        )
        await create_knowledge_document(
            session, organization_id=organization_b.id, actor_user_id=user_b.id,
            title="Private policy", content="The secret warehouse phrase is violet comet seven and belongs to another shop.",
        )
        await session.commit()
        results = await retrieve_knowledge(
            session, organization_id=organization_a.id,
            query="How long do I have for returns?", limit=5,
        )
        assert results
        assert {str(item["title"]) for item in results} == {"Return policy"}
        assert all("violet comet" not in str(item["content"]) for item in results)


@pytest.mark.asyncio
async def test_knowledge_duplicate_is_rejected_within_tenant(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.ai_service import AIConflict
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "knowledge-duplicate")
        text = "This is the same knowledge document content for duplicate tests."
        await create_knowledge_document(
            session, organization_id=organization.id, actor_user_id=user.id,
            title="FAQ", content=text,
        )
        await session.flush()
        with pytest.raises(AIConflict):
            await create_knowledge_document(
                session, organization_id=organization.id, actor_user_id=user.id,
                title="FAQ copy", content=text,
            )


@pytest.mark.asyncio
async def test_widget_key_and_visitor_token_are_hash_only(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "widget-key")
        widget, raw_key = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        assert widget.public_key_hash == hash_token(raw_key)
        assert raw_key != widget.public_key_hash
        assert len(widget.public_key_prefix) == 16
        conversation, visitor_token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        assert conversation.visitor_token_hash == hash_token(visitor_token)
        assert visitor_token != conversation.visitor_token_hash
        verified, _ = await get_widget_conversation(
            session, conversation_id=conversation.id, visitor_token=visitor_token,
        )
        assert verified.id == conversation.id
        with pytest.raises(AIAuthenticationError):
            await get_widget_conversation(
                session, conversation_id=conversation.id, visitor_token="wrong-token-value",
            )


class FakeCommerceConnector:
    def __init__(self, *, orders: list[NormalizedOrder] | None = None,
                 customers: list[NormalizedCustomer] | None = None,
                 products: list[object] | None = None) -> None:
        self.orders = orders or []
        self.customers = customers or []
        self.products = products or []
        self.product_searches: list[str | None] = []
        self.closed = False
        self.verification_requests: list[tuple[str, str]] = []

    async def list_products(self, search: str | None = None) -> SimpleNamespace:
        self.product_searches.append(search)
        return SimpleNamespace(results=self.products)

    async def find_orders(self, search: str) -> list[NormalizedOrder]:
        return self.orders

    async def request_order_verification(self, order_number: str, email: str) -> None:
        self.verification_requests.append((order_number, email))

    async def verify_order_verification(self, order_number: str, email: str, code: str) -> NormalizedOrder:
        if code != "042781":
            raise ConnectorError("upstream_http_400", "The verification code was rejected.")
        match = next((order for order in self.orders
                      if order.order_number == order_number
                      and (order.customer_email or "").casefold() == email.casefold()), None)
        if match is None:
            raise ConnectorError("upstream_http_400", "The verification code was rejected.")
        return match

    async def find_customers(self, search: str) -> list[NormalizedCustomer]:
        return self.customers

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("content", "expected_search"),
    [
        ("Everyday Canvas Tote", "everyday canvas tote"),
        (
            "Tell me about this product Everyday Canvas Tote",
            "everyday canvas tote",
        ),
        ("What products do you sell?", None),
        ("What kinds of products do you have?", None),
        ("Do you have products?", None),
        ("What do you sell?", None),
    ],
)
@pytest.mark.asyncio
async def test_widget_product_lookup_normalizes_customer_queries(
    test_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    expected_search: str | None,
) -> None:
    import app.modules.ai_service as ai_service

    product = SimpleNamespace(
        name="Everyday Canvas Tote",
        sku="UT-TOTE-001",
        price="450.00",
        currency="BDT",
        description="A reusable everyday canvas tote.",
        inventory=SimpleNamespace(in_stock=True),
    )
    fake = FakeCommerceConnector(products=[product])

    async def fake_connector(
        *_args: object, **_kwargs: object
    ) -> FakeCommerceConnector:
        return fake

    monkeypatch.setattr(ai_service, "_get_connector", fake_connector)

    async with test_session_factory() as session:
        organization, user = await create_identity(
            session, f"product-lookup-{uuid4().hex[:8]}"
        )
        widget, _key = await create_widget_installation(
            session,
            organization_id=organization.id,
            actor_user_id=user.id,
            name="Storefront",
            allowed_origins=["http://localhost:3001"],
        )
        conversation, visitor_token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1"
        )

        reply, _conversation, duplicate = await send_widget_message(
            session,
            conversation_id=conversation.id,
            visitor_token=visitor_token,
            client_message_id=uuid4(),
            content=content,
            client_ip="127.0.0.1",
        )

        assert duplicate is False
        assert reply.intent == "product_lookup"
        assert fake.product_searches == [expected_search]
        assert "Everyday Canvas Tote" in reply.content
        assert "450.00 BDT" in reply.content
        assert "In stock" in reply.content
        assert reply.citations_json[0]["sku"] == "UT-TOTE-001"
        assert fake.closed is True


@pytest.mark.parametrize(
    "content",
    [
        "hi",
        "hello",
        "good morning",
        "Can you help me?",
        "What is your return policy?",
    ],
)
def test_product_intent_does_not_capture_greetings_or_store_policies(
    content: str,
) -> None:
    assert _classify_intent(content) != "product_lookup"


@pytest.mark.asyncio
async def test_order_details_require_exact_order_and_checkout_email_match(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.ai_service as ai_service

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "order-verification")
        widget, _ = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        fake = FakeCommerceConnector(orders=[NormalizedOrder(
            external_id="order-id-1", order_number="ORD-100", status="shipped",
            currency="USD", total="49.99", customer_id="customer-1",
            customer_email="buyer@example.com", tracking_reference="TRACK-1",
            items=[{"product_name": "Classic Tee"}],
        )])

        async def fake_connector(*_args: object, **_kwargs: object) -> FakeCommerceConnector:
            return fake

        monkeypatch.setattr(ai_service, "_get_connector", fake_connector)
        first_reply, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(),
            content="Where is my order ORD-100? Checkout email buyer@example.com",
            client_ip="127.0.0.1",
        )
        assert "six-digit verification code" in first_reply.content
        assert conversation.verified_customer_id is None
        answer, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(), content="042781", client_ip="127.0.0.1",
        )
        assert "I verified order ORD-100" in answer.content
        assert "shipped" in answer.content
        assert conversation.verified_customer_id == "customer-1"
        assert fake.verification_requests == [("ORD-100", "buyer@example.com")]
        assert fake.closed


@pytest.mark.asyncio
async def test_order_data_is_not_disclosed_for_wrong_email(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.ai_service as ai_service

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "order-wrong-email")
        widget, _ = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        fake = FakeCommerceConnector(orders=[NormalizedOrder(
            external_id="order-id-2", order_number="ORD-200", status="delivered",
            currency="USD", total="120.00", customer_email="owner@example.com",
        )])

        async def fake_connector(*_args: object, **_kwargs: object) -> FakeCommerceConnector:
            return fake

        monkeypatch.setattr(ai_service, "_get_connector", fake_connector)
        first_reply, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(),
            content="Track order ORD-200, my email is someone-else@example.com",
            client_ip="127.0.0.1",
        )
        assert "six-digit verification code" in first_reply.content
        answer, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(), content="042781", client_ip="127.0.0.1",
        )
        assert "invalid or expired" in answer.content
        assert "delivered" not in answer.content
        assert conversation.verified_customer_id is None


@pytest.mark.asyncio
async def test_ticket_request_creates_pending_approval_not_live_ticket(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.ai_service as ai_service

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "ticket-approval")
        widget, _ = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        fake = FakeCommerceConnector(customers=[NormalizedCustomer(
            external_id="customer-9", email="buyer@example.com",
        )])
        conversation.verified_customer_email_hash = hash_token("buyer@example.com")

        async def fake_connector(*_args: object, **_kwargs: object) -> FakeCommerceConnector:
            return fake

        monkeypatch.setattr(ai_service, "_get_connector", fake_connector)
        answer, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(),
            content="My item arrived damaged. Please open a support ticket. buyer@example.com",
            client_ip="127.0.0.1",
        )
        assert "only be created after" in answer.content
        approval = await session.scalar(select(AIActionApproval).where(
            AIActionApproval.organization_id == organization.id,
            AIActionApproval.conversation_id == conversation.id,
        ))
        assert approval is not None
        assert approval.status == "pending"
        assert approval.action_type == "create_support_ticket"
        assert approval.action_payload["customer_id"] == "customer-9"
        assert approval.result_json is None
        assert fake.closed


@pytest.mark.asyncio
async def test_ticket_request_requires_email_verification_before_customer_lookup(
    test_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.ai_service as ai_service

    connector_calls = 0

    async def unexpected_connector(*_args: object, **_kwargs: object) -> FakeCommerceConnector:
        nonlocal connector_calls
        connector_calls += 1
        raise AssertionError("Customer lookup must not run before email verification.")

    monkeypatch.setattr(ai_service, "_get_connector", unexpected_connector)
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "ticket-needs-verification")
        widget, _ = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        answer, _conversation, _duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=token,
            client_message_id=uuid4(),
            content="My item arrived damaged. Please open a support ticket. buyer@example.com",
            client_ip="127.0.0.1",
        )
        assert "verify an order" in answer.content
        assert connector_calls == 0
        approval = await session.scalar(select(AIActionApproval).where(
            AIActionApproval.organization_id == organization.id,
            AIActionApproval.conversation_id == conversation.id,
        ))
        assert approval is None


@pytest.mark.asyncio
async def test_duplicate_widget_message_returns_its_exact_assistant_reply(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.ai_service import send_widget_message

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "widget-duplicate")
        widget, _key = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, visitor_token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        message_id = uuid4()
        user_message = AIMessage(
            organization_id=organization.id, conversation_id=conversation.id,
            role="user", content="Please talk to a human.", client_message_id=message_id,
        )
        session.add(user_message)
        await session.flush()
        assistant = AIMessage(
            organization_id=organization.id, conversation_id=conversation.id,
            role="assistant", content="Your human handoff is recorded.", intent="handoff",
            citations_json=[], in_reply_to_message_id=user_message.id,
        )
        conversation.status = "handed_off"
        session.add(assistant)
        await session.commit()
        result, _conversation, duplicate = await send_widget_message(
            session, conversation_id=conversation.id, visitor_token=visitor_token,
            client_message_id=message_id, content="Please talk to a human.",
            client_ip="127.0.0.1",
        )
        assert duplicate is True
        assert result.id == assistant.id
        assert result.content == "Your human handoff is recorded."


@pytest.mark.asyncio
async def test_conversation_history_is_tenant_filtered(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.ai_service import AINotFound, list_conversation_messages

    async with test_session_factory() as session:
        org_a, _ = await create_identity(session, "tenant-a")
        org_b, _ = await create_identity(session, "tenant-b")
        conversation = AIConversation(organization_id=org_a.id, channel="dashboard", status="open")
        session.add(conversation)
        await session.flush()
        session.add(AIMessage(
            organization_id=org_a.id, conversation_id=conversation.id,
            role="assistant", content="Tenant A private response.",
        ))
        await session.commit()
        with pytest.raises(AINotFound):
            await list_conversation_messages(
                session, organization_id=org_b.id, conversation_id=conversation.id,
            )


@pytest.mark.asyncio
async def test_ai_provider_uses_bounded_openai_compatible_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ai_llm_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(settings, "ai_llm_model", "test-model")

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert payload["model"] == "test-model"
        assert payload["max_completion_tokens"] == settings.ai_llm_max_tokens
        assert "max_tokens" not in payload
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hello from test."}}]})

    provider = AIChatProvider(transport=httpx.MockTransport(handler))
    assert await provider.complete([{"role": "user", "content": "Hi"}]) == "Hello from test."


@pytest.mark.asyncio
async def test_ai_provider_rejects_redirects() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://example.invalid"})

    provider = AIChatProvider(transport=httpx.MockTransport(handler))
    with pytest.raises(AIProviderError):
        await provider.complete([{"role": "user", "content": "Hi"}])


def test_ai_management_routes_require_authentication() -> None:
    with TestClient(app) as client:
        response = client.get(f"/api/v1/organizations/{uuid4()}/ai/settings")
    assert response.status_code == 401


def test_public_widget_route_rejects_unknown_installation(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/widget/utw_invalid-key/sessions",
            headers={"Origin": "http://localhost:3001"},
        )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_handoff_stops_automated_replies_and_staff_can_reply(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from app.modules.ai_service import AIConflict, send_staff_reply

    async with test_session_factory() as session:
        organization, user = await create_identity(session, "handoff-agent")
        widget, _key = await create_widget_installation(
            session, organization_id=organization.id, actor_user_id=user.id,
            name="Storefront", allowed_origins=["http://localhost:3001"],
        )
        conversation, visitor_token, _ = await create_widget_session(
            session, widget=widget, client_ip="127.0.0.1",
        )
        conversation.status = "handed_off"
        await session.commit()
        with pytest.raises(AIConflict):
            await send_widget_message(
                session, conversation_id=conversation.id, visitor_token=visitor_token,
                client_message_id=uuid4(), content="Any update?", client_ip="127.0.0.1",
            )
        reply = await send_staff_reply(
            session, organization_id=organization.id, conversation_id=conversation.id,
            actor_user_id=user.id, content="A team member is reviewing your request.",
        )
        await session.commit()
        assert reply.role == "agent"
        assert reply.content == "A team member is reviewing your request."
        assert conversation.status == "handed_off"


@pytest.mark.asyncio
async def test_approved_support_ticket_is_metered_and_executed_once(
    test_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.ai_service import approve_action_approval
    from app.modules.billing_models import UsageEvent
    from app.modules.connector_schemas import SupportTicketResult
    from app.modules.integration_models import IntegrationConnection
    import app.modules.ai_service as ai_service

    class TicketConnector:
        closed = False
        created = False

        async def create_support_ticket(self, payload: object) -> SupportTicketResult:
            self.created = True
            return SupportTicketResult(external_id="ticket-100", status="open")

        async def aclose(self) -> None:
            self.closed = True

    connector = TicketConnector()
    async with test_session_factory() as session:
        organization, user = await create_identity(session, "ticket-metering")
        integration = IntegrationConnection(
            organization_id=organization.id, provider="urban_threads",
            name="Commerce API", base_url="http://127.0.0.1:8001",
            status="connected", config_json={},
        )
        session.add(integration)
        await session.flush()
        settings_row = await ai_service.get_or_create_ai_settings(
            session, organization_id=organization.id,
        )
        settings_row.integration_id = integration.id
        conversation = AIConversation(
            organization_id=organization.id, channel="widget", status="handed_off",
        )
        session.add(conversation)
        await session.flush()
        approval = AIActionApproval(
            organization_id=organization.id, conversation_id=conversation.id,
            action_type="create_support_ticket", status="pending",
            idempotency_key="ticket-approval-metering-1",
            action_payload={
                "customer_id": "customer-1", "subject": "Damaged item",
                "description": "The item arrived damaged.",
            },
        )
        session.add(approval)
        await session.commit()

        async def fake_resolve_connector(*_args: object, **_kwargs: object) -> tuple[object, TicketConnector]:
            return integration, connector

        monkeypatch.setattr(ai_service, "resolve_connector", fake_resolve_connector)
        executed = await approve_action_approval(
            session, organization_id=organization.id,
            approval_id=approval.id, actor_user_id=user.id,
        )
        assert executed.status == "executed"
        assert executed.result_json == {"ticket_id": "ticket-100", "status": "open"}
        assert connector.created is True
        assert connector.closed is True

        usage = await session.scalar(select(UsageEvent).where(
            UsageEvent.organization_id == organization.id,
            UsageEvent.entitlement_key == "monthly_automation_runs",
            UsageEvent.idempotency_key == f"ai-approval:{approval.id}",
        ))
        assert usage is not None
        assert usage.quantity == 1


@pytest.mark.asyncio
async def test_ai_provider_rejects_remote_plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_llm_base_url", "http://provider.example.com/v1")
    provider = AIChatProvider()
    with pytest.raises(AIProviderError):
        await provider.complete([{"role": "user", "content": "Hi"}])
