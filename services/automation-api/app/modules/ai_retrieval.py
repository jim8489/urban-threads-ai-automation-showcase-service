
"""Tenant-filtered Unicode lexical and optional pgvector hybrid retrieval."""
import math
import re
from collections import Counter
from typing import TypedDict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.ai_models import KnowledgeChunk, KnowledgeDocument
from app.modules.embedding_service import EmbeddingUnavailable, embed_texts


class KnowledgeSearchResult(TypedDict):
    """Typed result returned by tenant-scoped knowledge retrieval."""

    document_id: UUID
    title: str
    chunk_index: int
    content: str
    page_number: int | None
    section_title: str | None
    score: float


# Unicode word groups preserve Bengali, Arabic, Latin and other scripts.
_TOKEN_RE = re.compile(r"[\w\u0980-\u09FF]{2,}", re.UNICODE)


def tokenize(value: str) -> list[str]:
    tokens = _TOKEN_RE.findall(value.casefold())
    # Bengali compound words often differ by inflection; character trigrams
    # add a script-neutral fallback without requiring an external tokenizer.
    grams: list[str] = []
    for token in tokens:
        if any("\u0980" <= char <= "\u09FF" for char in token) and len(token) >= 4:
            grams.extend(token[index:index + 3] for index in range(len(token) - 2))
    return tokens + grams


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

    query_vector: list[float] | None = None
    if settings.rag_embedding_enabled and session.get_bind().dialect.name == "postgresql":
        try:
            query_vector = (await embed_texts([query]))[0]
        except EmbeddingUnavailable:
            query_vector = None

    rows = await session.execute(
        select(KnowledgeChunk, KnowledgeDocument.title)
        .join(
            KnowledgeDocument,
            KnowledgeDocument.id == KnowledgeChunk.document_id,
        )
        .where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.archived_at.is_(None),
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

    lexical_rank = {str(chunk.id): index + 1 for index, (_score, chunk, _title) in enumerate(
        sorted(scored, key=lambda item: (item[0], item[1].created_at), reverse=True)
    )}
    by_id: dict[str, tuple[KnowledgeChunk, str]] = {
        str(chunk.id): (chunk, title) for _score, chunk, title in scored
    }
    fused: dict[str, float] = {}
    for identifier, rank in lexical_rank.items():
        fused[identifier] = fused.get(identifier, 0.0) + 0.65 / (60 + rank)

    if query_vector is not None:
        vector_rows = await session.execute(
            select(KnowledgeChunk, KnowledgeDocument.title)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.organization_id == organization_id,
                KnowledgeDocument.organization_id == organization_id,
                KnowledgeDocument.archived_at.is_(None),
                KnowledgeChunk.embedding.is_not(None),
            )
            .order_by(KnowledgeChunk.embedding.cosine_distance(query_vector))
            .limit(max(20, limit * 5))
        )
        for rank, (chunk, title) in enumerate(vector_rows.all(), start=1):
            identifier = str(chunk.id)
            by_id[identifier] = (chunk, title)
            fused[identifier] = fused.get(identifier, 0.0) + 0.35 / (60 + rank)

    ordered = sorted(fused.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [
        {
            "document_id": chunk.document_id,
            "title": title,
            "chunk_index": chunk.chunk_index,
            "content": chunk.content,
            "page_number": chunk.page_number,
            "section_title": chunk.section_title,
            "score": round(score, 6),
        }
        for identifier, score in ordered
        for chunk, title in [by_id[identifier]]
    ]
