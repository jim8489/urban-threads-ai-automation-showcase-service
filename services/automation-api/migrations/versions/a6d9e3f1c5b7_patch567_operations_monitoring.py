"""Persist integration health history and tenant operations alerts.

Revision ID: a6d9e3f1c5b7
Revises: f2a8c4d91b70
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a6d9e3f1c5b7"
down_revision = "f2a8c4d91b70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_health_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "integration_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("integration_connections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('healthy', 'unhealthy')",
            name="ck_integration_health_checks_status",
        ),
        sa.CheckConstraint("duration_ms >= 0", name="ck_integration_health_checks_duration"),
    )
    op.create_index(
        "ix_integration_health_org_checked",
        "integration_health_checks",
        ["organization_id", "checked_at"],
    )
    op.create_index(
        "ix_integration_health_connection_checked",
        "integration_health_checks",
        ["integration_id", "checked_at"],
    )

    op.create_table(
        "operations_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("fingerprint", sa.String(180), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("source_type", sa.String(60), nullable=False),
        sa.Column("source_id", sa.String(80), nullable=True),
        sa.Column("occurrence_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "acknowledged_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "organization_id", "fingerprint", name="uq_operations_alerts_org_fingerprint"
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name="ck_operations_alerts_severity",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved')",
            name="ck_operations_alerts_status",
        ),
        sa.CheckConstraint("occurrence_count >= 1", name="ck_operations_alerts_occurrences"),
    )
    op.create_index(
        "ix_operations_alerts_org_status_created",
        "operations_alerts",
        ["organization_id", "status", "last_seen_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_operations_alerts_org_status_created", table_name="operations_alerts")
    op.drop_table("operations_alerts")
    op.drop_index(
        "ix_integration_health_connection_checked",
        table_name="integration_health_checks",
    )
    op.drop_index(
        "ix_integration_health_org_checked",
        table_name="integration_health_checks",
    )
    op.drop_table("integration_health_checks")
