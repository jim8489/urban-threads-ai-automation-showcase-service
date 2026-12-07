"""Add an expiry timestamp to public widget visitor sessions."""
from alembic import op
import sqlalchemy as sa

revision = "a6d8c2f4b1e9"
down_revision = "f5c9a1d7e3b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_conversations",
        sa.Column("visitor_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_conversations", "visitor_token_expires_at")
