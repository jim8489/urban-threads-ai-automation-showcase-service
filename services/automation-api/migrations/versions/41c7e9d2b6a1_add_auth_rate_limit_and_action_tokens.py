"""Add persistent authentication rate limits and action tokens.

Revision ID: 41c7e9d2b6a1
Revises: 2a4b82a7a248
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "41c7e9d2b6a1"
down_revision: str | None = "2a4b82a7a248"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_rate_limit_buckets",
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "request_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "window_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "request_count >= 0",
            name="ck_auth_rate_limit_request_count",
        ),
        sa.PrimaryKeyConstraint("key_hash"),
    )

    op.create_index(
        "ix_auth_rate_limit_updated_at",
        "auth_rate_limit_buckets",
        ["updated_at"],
        unique=False,
    )

    op.create_table(
        "auth_action_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('email_verification', 'password_reset')",
            name="ck_auth_action_token_purpose",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )

    op.create_index(
        "ix_auth_action_tokens_user_purpose",
        "auth_action_tokens",
        ["user_id", "purpose"],
        unique=False,
    )

    op.create_index(
        "ix_auth_action_tokens_expires_at",
        "auth_action_tokens",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_action_tokens_expires_at",
        table_name="auth_action_tokens",
    )

    op.drop_index(
        "ix_auth_action_tokens_user_purpose",
        table_name="auth_action_tokens",
    )

    op.drop_table("auth_action_tokens")

    op.drop_index(
        "ix_auth_rate_limit_updated_at",
        table_name="auth_rate_limit_buckets",
    )

    op.drop_table("auth_rate_limit_buckets")