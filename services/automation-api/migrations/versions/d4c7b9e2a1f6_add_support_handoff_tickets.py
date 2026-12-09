# Add durable, idempotent AI support handover tickets.

from alembic import op
import sqlalchemy as sa


revision = "d4c7b9e2a1f6"
down_revision = "c8e2a7b4d9f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_support_handoff_tickets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("created_from_message_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("reason", sa.String(length=80), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('open','resolved')",
            name="ck_ai_support_handoff_ticket_status",
        ),
        sa.CheckConstraint(
            "reason IN ('customer_requested_human','staff_handoff')",
            name="ck_ai_support_handoff_ticket_reason",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["ai_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_from_message_id"], ["ai_messages.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id",
            name="uq_ai_support_handoff_ticket_conversation",
        ),
    )
    op.create_index(
        "ix_ai_support_handoff_tickets_org_status_created",
        "ai_support_handoff_tickets",
        ["organization_id", "status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ai_support_handoff_tickets_org_status_created",
        table_name="ai_support_handoff_tickets",
    )
    op.drop_table("ai_support_handoff_tickets")
