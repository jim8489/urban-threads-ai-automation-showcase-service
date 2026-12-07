
"""Tenant-filtered lexical retrieval for the first M5 knowledge assistant."""
import math
import re
from collections import Counter
from typing import TypedDict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_models import KnowledgeChunk, KnowledgeDocument


class KnowledgeSearchResult(TypedDict):
    """Typed result returned by tenant-scoped knowledge retrieval."""

    document_id: UUID
    title: str
    chunk_index: int
    content: str
    score: float


_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def tokenize(value: str) -> list[str]:
    return _TOKEN_RE.findall(value.casefold())


async def retrieve_knowledge(
    session: AsyncSession,
    *,
    organization_id: UUID,
    query: str,
    limit: int = 4,
) -> list[KnowledgeSearchResult]:
    """Return BM25-style chunks from this tenant only."""

    terms = tokenize(query)
    if not terms or not 1 <= limit <= 10:
        return []

    rows = await session.execute(
        select(KnowledgeChunk, KnowledgeDocument.title)
        .join(
            KnowledgeDocument,
            KnowledgeDocument.id == KnowledgeChunk.document_id,
        )
        .where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeDocument.organization_id == organization_id,
        )
        .order_by(KnowledgeChunk.created_at.desc())
        .limit(2000)
    )

    documents = [
        (chunk, title, tokenize(chunk.content))
        for chunk, title in rows.all()
    ]

    if not documents:
        return []

    document_frequency: Counter[str] = Counter()

    for _, _, tokens in documents:
        document_frequency.update(set(tokens))

    average_length = (
        sum(len(tokens) for _, _, tokens in documents)
        / max(1, len(documents))
    )

    scored: list[tuple[float, KnowledgeChunk, str]] = []

    for chunk, title, tokens in documents:
        frequencies = Counter(tokens)
        score = 0.0

        for term in set(terms):
            frequency = frequencies.get(term, 0)

            if not frequency:
                continue

            df = document_frequency.get(term, 0)

            inverse_document_frequency = math.log(
                1.0
                + (len(documents) - df + 0.5)
                / (df + 0.5)
            )

            denominator = frequency + 1.2 * (
                1.0 - 0.75
                + 0.75 * len(tokens) / max(1.0, average_length)
            )

            score += (
                inverse_document_frequency
                * (frequency * 2.2)
                / denominator
            )

        if score > 0:
            scored.append((score, chunk, title))

    scored.sort(
        key=lambda item: (item[0], item[1].created_at),
        reverse=True,
    )

    return [
        {
            "document_id": chunk.document_id,
            "title": title,
            "chunk_index": chunk.chunk_index,
            "content": chunk.content,
            "score": round(score, 4),
        }
        for score, chunk, title in scored[:limit]
    ]
