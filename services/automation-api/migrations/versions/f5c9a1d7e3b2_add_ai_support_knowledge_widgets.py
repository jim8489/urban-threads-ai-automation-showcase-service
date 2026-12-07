"""Add tenant-scoped AI support, knowledge, widget and approval tables.

Revision ID: f5c9a1d7e3b2
Revises: e4b8c2d91a60
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f5c9a1d7e3b2"
down_revision: str | None = "e4b8c2d91a60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("integration_id", sa.UUID(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("assistant_name", sa.String(80), server_default="Urban Threads Assistant", nullable=False),
        sa.Column("welcome_message", sa.Text(), server_default="Hi! How can I help you today?", nullable=False),
        sa.Column("system_instructions", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(assistant_name) BETWEEN 1 AND 80", name="ck_ai_settings_assistant_name"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["integration_id"], ["integration_connections.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", name="uq_ai_settings_organization"),
    )
    op.create_table(
        "ai_knowledge_documents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(title) BETWEEN 2 AND 180", name="ck_ai_knowledge_document_title"),
        sa.CheckConstraint("chunk_count >= 0", name="ck_ai_knowledge_document_chunks"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "content_sha256", name="uq_ai_knowledge_document_content"),
    )
    op.create_index("ix_ai_knowledge_documents_org_created", "ai_knowledge_documents", ["organization_id", "created_at"])
    op.create_table(
        "ai_knowledge_chunks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["ai_knowledge_documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_ai_knowledge_chunk_position"),
    )
    op.create_index("ix_ai_knowledge_chunks_org_document", "ai_knowledge_chunks", ["organization_id", "document_id"])
    op.create_table(
        "ai_widget_installations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("public_key_prefix", sa.String(24), nullable=False),
        sa.Column("public_key_hash", sa.String(64), nullable=False),
        sa.Column("allowed_origins", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(name) BETWEEN 2 AND 120", name="ck_ai_widget_name"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("public_key_prefix", name="uq_ai_widget_public_key_prefix"),
    )
    op.create_index("ix_ai_widget_installations_org_active", "ai_widget_installations", ["organization_id", "is_active"])
    op.create_table(
        "ai_conversations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("widget_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.String(16), server_default="widget", nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("visitor_token_hash", sa.String(64), nullable=True),
        sa.Column("verified_customer_id", sa.String(80), nullable=True),
        sa.Column("verified_customer_email_hash", sa.String(64), nullable=True),
        sa.Column("handoff_reason", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("channel IN ('widget','dashboard')", name="ck_ai_conversations_channel"),
        sa.CheckConstraint("status IN ('open','handed_off','resolved')", name="ck_ai_conversations_status"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["widget_id"], ["ai_widget_installations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_conversations_org_status_updated", "ai_conversations", ["organization_id", "status", "updated_at"])
    op.create_index("ix_ai_conversations_widget_created", "ai_conversations", ["widget_id", "created_at"])
    op.create_table(
        "ai_messages",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(40), nullable=True),
        sa.Column("citations_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("client_message_id", sa.UUID(), nullable=True),
        sa.Column("in_reply_to_message_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("role IN ('user','assistant','agent')", name="ck_ai_messages_role"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["ai_conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["in_reply_to_message_id"], ["ai_messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "client_message_id", name="uq_ai_messages_client_message"),
    )
    op.create_index("ix_ai_messages_org_conversation_created", "ai_messages", ["organization_id", "conversation_id", "created_at"])
    op.create_table(
        "ai_action_approvals",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("action_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("action_payload", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("last_error_code", sa.String(80), nullable=True),
        sa.Column("reviewed_by_user_id", sa.UUID(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("action_type IN ('create_support_ticket')", name="ck_ai_action_approval_type"),
        sa.CheckConstraint("status IN ('pending','processing','executed','rejected','failed')", name="ck_ai_action_approval_status"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["ai_conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_ai_action_approval_idempotency"),
    )
    op.create_index("ix_ai_action_approvals_org_status_created", "ai_action_approvals", ["organization_id", "status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_action_approvals_org_status_created", table_name="ai_action_approvals")
    op.drop_table("ai_action_approvals")
    op.drop_index("ix_ai_messages_org_conversation_created", table_name="ai_messages")
    op.drop_table("ai_messages")
    op.drop_index("ix_ai_conversations_widget_created", table_name="ai_conversations")
    op.drop_index("ix_ai_conversations_org_status_updated", table_name="ai_conversations")
    op.drop_table("ai_conversations")
    op.drop_index("ix_ai_widget_installations_org_active", table_name="ai_widget_installations")
    op.drop_table("ai_widget_installations")
    op.drop_index("ix_ai_knowledge_chunks_org_document", table_name="ai_knowledge_chunks")
    op.drop_table("ai_knowledge_chunks")
    op.drop_index("ix_ai_knowledge_documents_org_created", table_name="ai_knowledge_documents")
    op.drop_table("ai_knowledge_documents")
    op.drop_table("ai_settings")
