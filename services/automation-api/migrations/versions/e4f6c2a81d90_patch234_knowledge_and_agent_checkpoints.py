"""Patch 2–4: knowledge provenance/vector search and durable agent checkpoints."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "e4f6c2a81d90"
down_revision = "d4c7b9e2a1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("source_filename", sa.String(255), nullable=True),
    )
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("source_content_type", sa.String(100), nullable=True),
    )
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("source_sha256", sa.String(64), nullable=True),
    )
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("source_bytes", sa.LargeBinary(), nullable=True),
    )
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("processing_status", sa.String(24), server_default="indexed", nullable=False),
    )
    op.add_column(
        "ai_knowledge_documents",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_ai_knowledge_documents_org_source_hash",
        "ai_knowledge_documents",
        ["organization_id", "source_sha256"],
    )
    op.add_column("ai_knowledge_chunks", sa.Column("page_number", sa.Integer(), nullable=True))
    op.add_column("ai_knowledge_chunks", sa.Column("section_title", sa.String(180), nullable=True))
    op.add_column("ai_knowledge_chunks", sa.Column("embedding", Vector(1024), nullable=True))
    op.execute(
        "CREATE INDEX ix_ai_knowledge_chunks_embedding_hnsw "
        "ON ai_knowledge_chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_ai_knowledge_chunks_embedding_hnsw")
    op.drop_column("ai_knowledge_chunks", "embedding")
    op.drop_column("ai_knowledge_chunks", "section_title")
    op.drop_column("ai_knowledge_chunks", "page_number")
    op.drop_index("ix_ai_knowledge_documents_org_source_hash", table_name="ai_knowledge_documents")
    op.drop_column("ai_knowledge_documents", "archived_at")
    op.drop_column("ai_knowledge_documents", "processing_status")
    op.drop_column("ai_knowledge_documents", "source_bytes")
    op.drop_column("ai_knowledge_documents", "source_sha256")
    op.drop_column("ai_knowledge_documents", "source_content_type")
    op.drop_column("ai_knowledge_documents", "source_filename")
