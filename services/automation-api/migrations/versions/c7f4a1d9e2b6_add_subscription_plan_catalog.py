
"""Add subscription plan catalog, prices and entitlements."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c7f4a1d9e2b6"
down_revision = "52d9a7f3c8e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_plans",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "is_public",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "trial_days",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "sort_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "code = lower(code) AND length(code) >= 2",
            name="ck_subscription_plans_code",
        ),
        sa.CheckConstraint(
            "trial_days >= 0 AND trial_days <= 90",
            name="ck_subscription_plans_trial_days",
        ),
        sa.CheckConstraint(
            "sort_order >= 0",
            name="ck_subscription_plans_sort_order",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "code",
            name="uq_subscription_plans_code",
        ),
    )

    op.create_index(
        "ix_subscription_plans_catalog",
        "subscription_plans",
        ["is_active", "is_public", "sort_order"],
    )

    op.create_table(
        "plan_prices",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("billing_interval", sa.String(length=16), nullable=False),
        sa.Column("unit_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_plan_prices_currency",
        ),
        sa.CheckConstraint(
            "billing_interval IN ('monthly', 'yearly')",
            name="ck_plan_prices_interval",
        ),
        sa.CheckConstraint(
            "unit_amount_minor >= 0",
            name="ck_plan_prices_amount",
        ),
        sa.CheckConstraint(
            "version >= 1",
            name="ck_plan_prices_version",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["subscription_plans.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id",
            "currency",
            "billing_interval",
            "version",
            name="uq_plan_prices_version",
        ),
    )

    op.create_index(
        "uq_plan_prices_active_currency_interval",
        "plan_prices",
        ["plan_id", "currency", "billing_interval"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )

    op.create_table(
        "plan_entitlements",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "entitlement_key",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["subscription_plans.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id",
            "entitlement_key",
            name="uq_plan_entitlements_key",
        ),
    )


def downgrade() -> None:
    op.drop_table("plan_entitlements")

    op.drop_index(
        "uq_plan_prices_active_currency_interval",
        table_name="plan_prices",
    )
    op.drop_table("plan_prices")

    op.drop_index(
        "ix_subscription_plans_catalog",
        table_name="subscription_plans",
    )
    op.drop_table("subscription_plans")
