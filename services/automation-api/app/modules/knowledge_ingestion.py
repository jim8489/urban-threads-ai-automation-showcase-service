"""Bounded tenant knowledge file parsing, provenance and optional embedding."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_models import KnowledgeChunk, KnowledgeDocument
from app.modules.embedding_service import EmbeddingUnavailable, embed_texts

MAX_SOURCE_BYTES = 10 * 1024 * 1024
MAX_SOURCE_CHARS = 500_000
MAX_PDF_PAGES = 25
MAX_DOCX_MEMBERS = 2000
MAX_DOCX_MEMBER_BYTES = 20 * 1024 * 1024
MAX_DOCX_TOTAL_BYTES = 50 * 1024 * 1024
ALLOWED_SUFFIXES = {".pdf", ".docx", ".txt", ".md", ".markdown"}


class KnowledgeIngestionError(ValueError):
    """A source file could not be safely parsed or indexed."""


@dataclass(frozen=True, slots=True)
class SourceSection:
    text: str
    page_number: int | None
    section_title: str | None


def _safe_filename(name: str) -> str:
    basename = PurePosixPath(name.replace("\\", "/")).name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", basename).strip(" .")
    if not cleaned or len(cleaned) > 180:
        raise KnowledgeIngestionError("filename_invalid")
    return cleaned


def _chunk_sections(
    sections: list[SourceSection], *, size: int = 1200, overlap: int = 140
) -> list[SourceSection]:
    chunks: list[SourceSection] = []
    for section in sections:
        text = section.text.strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(len(text), start + size)
            if end < len(text):
                boundary = max(
                    text.rfind("\n", start + size // 2, end),
                    text.rfind(". ", start + size // 2, end),
                )
                if boundary > start:
                    end = boundary + (1 if text[boundary : boundary + 1] == "." else 0)
            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    SourceSection(piece[: size + 2], section.page_number, section.section_title)
                )
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks


def _parse_pdf(raw: bytes) -> list[SourceSection]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
            raise KnowledgeIngestionError("pdf_page_count_or_encryption_invalid")
        sections = [
            SourceSection((page.extract_text() or "")[:MAX_SOURCE_CHARS], index + 1, None)
            for index, page in enumerate(reader.pages)
        ]
    except KnowledgeIngestionError:
        raise
    except Exception as exc:
        raise KnowledgeIngestionError("pdf_parse_failed") from exc
    return sections


def _validate_docx_archive(raw: bytes) -> None:
    """Reject oversized or suspicious ZIP members before python-docx expands them."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if not 1 <= len(members) <= MAX_DOCX_MEMBERS:
                raise KnowledgeIngestionError("docx_member_count_invalid")
            total_size = 0
            names: set[str] = set()
            for member in members:
                name = member.filename.replace("\\", "/")
                parts = name.split("/")
                if name.startswith("/") or ".." in parts or name in names:
                    raise KnowledgeIngestionError("docx_member_path_invalid")
                names.add(name)
                if member.flag_bits & 0x1:
                    raise KnowledgeIngestionError("docx_encrypted_member_not_supported")
                if member.file_size > MAX_DOCX_MEMBER_BYTES:
                    raise KnowledgeIngestionError("docx_member_size_invalid")
                total_size += member.file_size
                if total_size > MAX_DOCX_TOTAL_BYTES:
                    raise KnowledgeIngestionError("docx_uncompressed_size_invalid")
                if member.file_size and member.compress_size == 0:
                    raise KnowledgeIngestionError("docx_compression_ratio_invalid")
                if member.compress_size and member.file_size / member.compress_size > 1000:
                    raise KnowledgeIngestionError("docx_compression_ratio_invalid")
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise KnowledgeIngestionError("docx_package_structure_invalid")
    except KnowledgeIngestionError:
        raise
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        raise KnowledgeIngestionError("docx_archive_invalid") from exc


def _parse_docx(raw: bytes) -> list[SourceSection]:
    from docx import Document

    _validate_docx_archive(raw)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) > 2000 or sum(item.file_size for item in members) > 50 * 1024 * 1024:
                raise KnowledgeIngestionError("docx_uncompressed_size_invalid")
            if any(
                item.file_size > 20 * 1024 * 1024
                or (item.file_size > 0 and item.file_size / max(item.compress_size, 1) > 200)
                for item in members
            ):
                raise KnowledgeIngestionError("docx_member_size_or_ratio_invalid")
        document = Document(io.BytesIO(raw))
        sections: list[SourceSection] = []
        current_heading: str | None = None
        paragraphs: list[str] = []
        extracted_characters = 0
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            extracted_characters += len(text)
            if extracted_characters > MAX_SOURCE_CHARS:
                raise KnowledgeIngestionError("extracted_text_length_invalid")
            style = (paragraph.style.name if paragraph.style else "").casefold()
            if style.startswith("heading"):
                if paragraphs:
                    sections.append(SourceSection("\n".join(paragraphs), None, current_heading))
                    paragraphs = []
                current_heading = text[:180]
            else:
                paragraphs.append(text)
        if paragraphs:
            sections.append(SourceSection("\n".join(paragraphs), None, current_heading))
        return sections
    except KnowledgeIngestionError:
        raise
    except Exception as exc:
        raise KnowledgeIngestionError("docx_parse_failed") from exc


def _parse_text(raw: bytes, suffix: str) -> list[SourceSection]:
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise KnowledgeIngestionError("text_file_must_be_utf8") from exc
    sections: list[SourceSection] = []
    current_heading: str | None = None
    current: list[str] = []
    for line in text.splitlines():
        heading = (
            re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
            if suffix in {".md", ".markdown"}
            else None
        )
        if heading:
            if current:
                sections.append(SourceSection("\n".join(current), None, current_heading))
                current = []
            current_heading = heading.group(1).strip()[:180]
        else:
            current.append(line)
    if current:
        sections.append(SourceSection("\n".join(current), None, current_heading))
    return sections


async def ingest_knowledge_file(
    session: AsyncSession,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    filename: str,
    content_type: str,
    raw: bytes,
) -> KnowledgeDocument:
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise KnowledgeIngestionError("source_size_invalid")
    safe_name = _safe_filename(filename)
    suffix = PurePosixPath(safe_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise KnowledgeIngestionError("file_type_not_supported")
    if suffix == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise KnowledgeIngestionError("pdf_signature_invalid")
        sections = _parse_pdf(raw)
        normalized_type = "application/pdf"
    elif suffix == ".docx":
        if not raw.startswith(b"PK") or not zipfile.is_zipfile(io.BytesIO(raw)):
            raise KnowledgeIngestionError("docx_signature_invalid")
        sections = _parse_docx(raw)
        normalized_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        sections = _parse_text(raw, suffix)
        normalized_type = "text/markdown" if suffix in {".md", ".markdown"} else "text/plain"
    full_text = "\n\n".join(section.text for section in sections).strip()
    if len(full_text) > MAX_SOURCE_CHARS:
        raise KnowledgeIngestionError("extracted_text_length_invalid")
    digest = hashlib.sha256(raw).hexdigest()
    duplicate = await session.scalar(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.content_sha256 == digest,
        )
        .with_for_update()
    )
    if duplicate is not None:
        if duplicate.archived_at is not None:
            # Re-uploading the same source is an explicit restore; the retained
            # bytes, page provenance and embeddings remain unchanged.
            duplicate.archived_at = None
            await session.flush()
            return duplicate
        raise KnowledgeIngestionError("duplicate_knowledge_source")
    if len(full_text) < 20:
        document = KnowledgeDocument(
            organization_id=organization_id,
            title=safe_name[:180],
            content_sha256=digest,
            chunk_count=0,
            created_by_user_id=actor_user_id,
            source_filename=safe_name,
            source_content_type=normalized_type,
            source_sha256=digest,
            source_bytes=raw,
            processing_status="needs_review",
        )
        session.add(document)
        await session.flush()
        return document
    chunks = _chunk_sections(sections)
    if not 1 <= len(chunks) <= 1000:
        raise KnowledgeIngestionError("chunk_count_out_of_range")
    document = KnowledgeDocument(
        organization_id=organization_id,
        title=safe_name[:180],
        content_sha256=digest,
        chunk_count=len(chunks),
        created_by_user_id=actor_user_id,
        source_filename=safe_name,
        source_content_type=normalized_type,
        source_sha256=digest,
        source_bytes=raw,
    )
    session.add(document)
    await session.flush()
    vectors: list[list[float] | None] = [None] * len(chunks)
    try:
        embedded: list[list[float] | None] = []
        for offset in range(0, len(chunks), 64):
            batch = [item.text for item in chunks[offset : offset + 64]]
            embedded.extend(await embed_texts(batch))
        vectors = embedded
        document.processing_status = "embedded"
    except EmbeddingUnavailable:
        # Indexing remains usable with Unicode lexical search. Missing embeddings
        # are visible in metadata and can be populated by a future reindex job.
        document.processing_status = "lexical_only"
    session.add_all(
        [
            KnowledgeChunk(
                organization_id=organization_id,
                document_id=document.id,
                chunk_index=index,
                content=item.text,
                page_number=item.page_number,
                section_title=item.section_title,
                embedding=vectors[index],
            )
            for index, item in enumerate(chunks)
        ]
    )
    await session.flush()
    return document
