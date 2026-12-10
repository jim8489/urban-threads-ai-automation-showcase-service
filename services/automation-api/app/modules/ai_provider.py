"""OpenAI Chat Completions-compatible transport for hosted inference providers."""
import ipaddress
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import settings


class AIProviderError(RuntimeError):
    """Safe provider failure; upstream response bodies are never exposed."""

    def __init__(self, code: str) -> None:
        super().__init__("The AI provider is temporarily unavailable.")
        self.code = code


class AIChatProvider:
    """Small HTTP-only adapter compatible with OpenAI chat-completions APIs."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = settings.ai_llm_base_url.rstrip("/")
        self.model = settings.ai_llm_model
        self.timeout = httpx.Timeout(settings.ai_llm_timeout_seconds, connect=5.0, pool=5.0)
        self.transport = transport

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        """Stream text deltas from an OpenAI-compatible chat-completions endpoint.

        Redirects, ambient proxy configuration and unbounded response bodies are
        deliberately disabled. The caller remains responsible for persisting the
        final assembled answer exactly once.
        """
        try:
            parsed = urlsplit(self.base_url)
            hostname = (parsed.hostname or "").lower().rstrip(".")
            port = parsed.port
        except ValueError as exc:
            raise AIProviderError("provider_configuration_invalid") from exc
        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not 1 <= len(self.model) <= 160
        ):
            raise AIProviderError("provider_configuration_invalid")
        local_host = hostname in {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"}
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global and not local_host:
            raise AIProviderError("provider_configuration_invalid")
        if parsed.scheme == "http" and not local_host:
            raise AIProviderError("provider_configuration_requires_tls")
        if port == 0:
            raise AIProviderError("provider_configuration_invalid")

        headers = {"Accept": "text/event-stream", "Content-Type": "application/json"}
        if settings.ai_llm_api_key is not None:
            key = settings.ai_llm_api_key.get_secret_value().strip()
            if key:
                headers["Authorization"] = f"Bearer {key}"
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_completion_tokens": settings.ai_llm_max_tokens,
            "stream": True,
        }
        total_bytes = 0
        total_characters = 0
        received_content = False
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=False,
                trust_env=False,
                transport=self.transport,
            ) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", headers=headers, json=body
                ) as response:
                    if 300 <= response.status_code < 400:
                        raise AIProviderError("provider_redirect_disallowed")
                    if response.status_code >= 400:
                        raise AIProviderError("provider_http_error")
                    content_type = response.headers.get("Content-Type", "").lower()
                    if "text/event-stream" not in content_type and "application/json" not in content_type:
                        raise AIProviderError("provider_response_invalid")
                    content_length = response.headers.get("Content-Length")
                    if content_length and content_length.isdigit() and int(content_length) > 512_000:
                        raise AIProviderError("provider_response_too_large")
                    async for line in response.aiter_lines():
                        total_bytes += len(line.encode("utf-8", errors="replace")) + 1
                        if total_bytes > 512_000:
                            raise AIProviderError("provider_response_too_large")
                        if not line or line.startswith(":") or line.startswith("event:"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        data_text = line[5:].strip()
                        if data_text == "[DONE]":
                            break
                        try:
                            data: Any = json.loads(data_text)
                        except (json.JSONDecodeError, TypeError) as exc:
                            raise AIProviderError("provider_response_invalid") from exc
                        try:
                            delta = data["choices"][0].get("delta", {}).get("content", "")
                        except (KeyError, IndexError, AttributeError, TypeError) as exc:
                            raise AIProviderError("provider_response_invalid") from exc
                        if delta is None:
                            continue
                        if not isinstance(delta, str):
                            raise AIProviderError("provider_response_invalid")
                        if not delta:
                            continue
                        remaining = 12_000 - total_characters
                        if remaining <= 0:
                            break
                        delta = delta[:remaining]
                        total_characters += len(delta)
                        received_content = True
                        yield delta
        except AIProviderError:
            raise
        except (httpx.HTTPError, TimeoutError) as exc:
            raise AIProviderError("provider_connection_error") from exc
        if not received_content:
            raise AIProviderError("provider_response_empty")

    async def complete(self, messages: list[dict[str, str]]) -> str:
        try:
            parsed = urlsplit(self.base_url)
            hostname = (parsed.hostname or "").lower().rstrip(".")
            port = parsed.port
        except ValueError as exc:
            raise AIProviderError("provider_configuration_invalid") from exc
        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not 1 <= len(self.model) <= 160
        ):
            raise AIProviderError("provider_configuration_invalid")
        local_host = hostname in {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"}
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global and not local_host:
            raise AIProviderError("provider_configuration_invalid")
        if parsed.scheme == "http" and not local_host:
            raise AIProviderError("provider_configuration_requires_tls")
        if port == 0:
            raise AIProviderError("provider_configuration_invalid")
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if settings.ai_llm_api_key is not None:
            key = settings.ai_llm_api_key.get_secret_value().strip()
            if key:
                headers["Authorization"] = f"Bearer {key}"
        body = {"model": self.model, "messages": messages, "temperature": 0.2, "max_completion_tokens": settings.ai_llm_max_tokens}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=False, trust_env=False,
                transport=self.transport,
            ) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", headers=headers, json=body
                ) as response:
                    if 300 <= response.status_code < 400:
                        raise AIProviderError("provider_redirect_disallowed")
                    if response.status_code >= 400:
                        raise AIProviderError("provider_http_error")
                    content_length = response.headers.get("Content-Length")
                    if content_length and content_length.isdigit() and int(content_length) > 512_000:
                        raise AIProviderError("provider_response_too_large")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(raw) + len(chunk) > 512_000:
                            raise AIProviderError("provider_response_too_large")
                        raw.extend(chunk)
        except AIProviderError:
            raise
        except (httpx.HTTPError, TimeoutError) as exc:
            raise AIProviderError("provider_connection_error") from exc
        try:
            data: Any = json.loads(bytes(raw))
            content = data["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("provider_response_invalid") from exc
        if not isinstance(content, str) or not content.strip():
            raise AIProviderError("provider_response_empty")
        return content.strip()[:12000]
