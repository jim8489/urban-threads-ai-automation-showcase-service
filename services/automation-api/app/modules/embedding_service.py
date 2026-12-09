"""Optional tenant knowledge embedding adapter backed by a local Ollama endpoint."""
from __future__ import annotations

import math
from typing import Any

import httpx

from app.core.config import settings


class EmbeddingUnavailable(RuntimeError):
    """The local embedding service is disabled or unavailable."""


def _normalise_vector(value: Any, dimensions: int) -> list[float]:
    if not isinstance(value, list) or len(value) != dimensions:
        raise EmbeddingUnavailable("embedding_dimension_mismatch")
    result: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (float, int)):
            raise EmbeddingUnavailable("embedding_contains_non_numeric_value")
        number = float(item)
        if not math.isfinite(number):
            raise EmbeddingUnavailable("embedding_contains_non_finite_value")
        result.append(number)
    return result


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Request bounded embeddings; no third-party cloud service is contacted."""
    if not settings.rag_embedding_enabled:
        raise EmbeddingUnavailable("embeddings_disabled")
    if not texts or len(texts) > 64 or any(not item.strip() or len(item) > 6000 for item in texts):
        raise EmbeddingUnavailable("embedding_input_out_of_range")
    if len(settings.rag_embedding_model) > 120 or not settings.rag_embedding_model.strip():
        raise EmbeddingUnavailable("embedding_model_invalid")
    payload = {"model": settings.rag_embedding_model, "input": texts}
    try:
        timeout = httpx.Timeout(45.0, connect=4.0)
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False
        ) as client:
            response = await client.post(settings.rag_embedding_base_url, json=payload)
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise EmbeddingUnavailable("embedding_service_unavailable") from exc
    vectors = body.get("embeddings") if isinstance(body, dict) else None
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise EmbeddingUnavailable("embedding_response_invalid")
    return [_normalise_vector(item, settings.rag_embedding_dimensions) for item in vectors]
