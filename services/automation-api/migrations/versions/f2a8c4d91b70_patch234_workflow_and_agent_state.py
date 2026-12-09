"""Patch 4: workflow retry generations, simulated delivery and agent checkpoints."""
from alembic import op
import sqlalchemy as sa

revision = "f2a8c4d91b70"
down_revision = "e4f6c2a81d90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("retry_generation", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "workflow_actions",
        sa.Column("delivery_attempt_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "workflow_actions",
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("workflow_actions", sa.Column("delivery_result_json", sa.JSON(), nullable=True))
    op.alter_column(
        "workflow_actions",
        "delivery_state",
        existing_type=sa.String(length=32),
        server_default="pending_simulation",
    )
    op.create_table(
        "agent_checkpoints",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("agent_run_id", sa.UUID(), nullable=False),
        sa.Column("node_index", sa.Integer(), nullable=False),
        sa.Column("node_name", sa.String(80), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column(
            "started_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_run_id", "node_index", name="uq_agent_checkpoint_node"),
    )
    op.create_index(
        "ix_agent_checkpoints_org_run",
        "agent_checkpoints",
        ["organization_id", "agent_run_id", "node_index"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_checkpoints_org_run", table_name="agent_checkpoints")
    op.drop_table("agent_checkpoints")
    op.alter_column(
        "workflow_actions",
        "delivery_state",
        existing_type=sa.String(length=32),
        server_default="internal_record_only",
    )
    op.drop_column("workflow_actions", "delivery_result_json")
    op.drop_column("workflow_actions", "delivered_at")
    op.drop_column("workflow_actions", "delivery_attempt_count")
    op.drop_column("workflow_runs", "retry_generation")
