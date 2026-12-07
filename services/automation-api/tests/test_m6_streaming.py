"""M6 regression coverage for provider streaming and the private order-code parser."""
import json

import httpx
import pytest

from app.core.config import settings
from app.modules.ai_provider import AIChatProvider, AIProviderError
from app.modules.ai_service import _extract_verification_code, widget_session_is_expired


@pytest.mark.asyncio
async def test_provider_stream_yields_openai_compatible_sse_deltas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_llm_base_url", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(settings, "ai_llm_model", "test-model")
    monkeypatch.setattr(settings, "ai_llm_timeout_seconds", 10.0)
    monkeypatch.setattr(settings, "ai_llm_api_key", None)

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        assert body["model"] == "test-model"
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=(
                'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":" world"}}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    provider = AIChatProvider(transport=httpx.MockTransport(handler))
    chunks = [chunk async for chunk in provider.stream([{"role": "user", "content": "hello"}])]
    assert chunks == ["Hello", " world"]


@pytest.mark.asyncio
async def test_provider_stream_rejects_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_llm_base_url", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(settings, "ai_llm_model", "test-model")
    monkeypatch.setattr(settings, "ai_llm_timeout_seconds", 10.0)
    monkeypatch.setattr(settings, "ai_llm_api_key", None)

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://example.invalid/redirect"})

    provider = AIChatProvider(transport=httpx.MockTransport(handler))
    with pytest.raises(AIProviderError) as error:
        _ = [chunk async for chunk in provider.stream([{"role": "user", "content": "hello"}])]
    assert error.value.code == "provider_redirect_disallowed"


def test_order_verification_code_parser_accepts_six_digits_only() -> None:
    assert _extract_verification_code("Your code is 042781") == "042781"
    assert _extract_verification_code("Code: 12345") is None
    assert _extract_verification_code("Order UT-2026-1001") is None
    assert _extract_verification_code("1234567") is None


def test_widget_session_expiry_rejects_expired_and_missing_expiry() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    assert widget_session_is_expired(None, now=now) is True
    assert widget_session_is_expired(now - timedelta(seconds=1), now=now) is True
    assert widget_session_is_expired(now + timedelta(seconds=1), now=now) is False
