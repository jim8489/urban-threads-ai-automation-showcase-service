"""Add invoice billing reason and idempotency key.

Revision ID: d2a6c8e4f1b3
Revises: d1e5f7a9c3b2
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "d2a6c8e4f1b3"
down_revision: str | None = "d1e5f7a9c3b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invoices",
        sa.Column(
            "billing_reason",
            sa.String(length=40),
            server_default="manual",
            nullable=False,
        ),
    )

    op.add_column(
        "invoices",
        sa.Column(
            "idempotency_key",
            sa.String(length=160),
            nullable=True,
        ),
    )

    op.create_check_constraint(
        "ck_invoices_billing_reason",
        "invoices",
        "billing_reason IN "
        "('manual', 'subscription_start', 'subscription_renewal')",
    )

    op.create_unique_constraint(
        "uq_invoices_idempotency_key",
        "invoices",
        ["idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_invoices_idempotency_key",
        "invoices",
        type_="unique",
    )
    op.drop_constraint(
        "ck_invoices_billing_reason",
        "invoices",
        type_="check",
    )
    op.drop_column("invoices", "idempotency_key")
    op.drop_column("invoices", "billing_reason")
