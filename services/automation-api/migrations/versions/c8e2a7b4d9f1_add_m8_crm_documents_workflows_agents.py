"""M8 CRM sync, documents, deterministic workflows and bounded agent trails."""
from alembic import op
import sqlalchemy as sa

revision = "c8e2a7b4d9f1"
down_revision = "b7a4d9e2c6f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("crm_leads",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=False), sa.Column("email", sa.String(320), nullable=False),
        sa.Column("normalized_email", sa.String(320), nullable=False), sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("phone", sa.String(40), nullable=True), sa.Column("company", sa.String(160), nullable=True),
        sa.Column("source", sa.String(60), server_default="console", nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False), sa.Column("sync_status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("external_lead_id", sa.String(80), nullable=True), sa.Column("sync_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_sync_error", sa.String(80), nullable=True), sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("organization_id", "normalized_email", name="uq_crm_leads_org_email"))
    op.create_index("ix_crm_leads_org_sync_status", "crm_leads", ["organization_id", "sync_status", "created_at"])

    op.create_table("m8_documents",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=False), sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("original_bytes", sa.LargeBinary(), nullable=False), sa.Column("extracted_text", sa.Text(), server_default="", nullable=False),
        sa.Column("extracted_fields", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("validation_issues", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("status", sa.String(24), server_default="received", nullable=False), sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("erp_invoice_draft_id", sa.String(80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="RESTRICT"), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "sha256", name="uq_m8_documents_org_sha256"))
    op.create_index("ix_m8_documents_org_status_created", "m8_documents", ["organization_id", "status", "created_at"])

    op.create_table("workflow_definitions",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("trigger_event", sa.String(100), nullable=False), sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("steps_json", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("slug", "version", name="uq_workflow_definition_slug_version"))
    op.create_table("workflow_runs",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("definition_id", sa.UUID(), nullable=False), sa.Column("triggered_by_user_id", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False), sa.Column("event_payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False), sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(80), nullable=True), sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True), sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["definition_id"], ["workflow_definitions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["triggered_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_workflow_runs_org_idempotency"))
    op.create_index("ix_workflow_runs_org_status_created", "workflow_runs", ["organization_id", "status", "created_at"])
    op.create_table("workflow_step_executions",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False), sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("step_key", sa.String(80), nullable=False), sa.Column("attempt", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(16), nullable=False), sa.Column("input_json", sa.JSON(), nullable=False), sa.Column("output_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True), sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["workflow_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("run_id", "step_key", "attempt", name="uq_workflow_step_attempt"))
    op.create_table("workflow_actions",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False), sa.Column("workflow_run_id", sa.UUID(), nullable=False),
        sa.Column("action_type", sa.String(80), nullable=False), sa.Column("title", sa.String(180), nullable=False), sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("delivery_state", sa.String(32), server_default="internal_record_only", nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workflow_run_id"], ["workflow_runs.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_workflow_actions_org_created", "workflow_actions", ["organization_id", "created_at"])

    op.create_table("agent_runs",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False), sa.Column("initiated_by_user_id", sa.UUID(), nullable=False),
        sa.Column("agent_type", sa.String(80), nullable=False), sa.Column("status", sa.String(16), server_default="running", nullable=False),
        sa.Column("input_json", sa.JSON(), nullable=False), sa.Column("result_json", sa.JSON(), nullable=True), sa.Column("budget_json", sa.JSON(), nullable=False),
        sa.Column("step_count", sa.Integer(), server_default="0", nullable=False), sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["initiated_by_user_id"], ["users.id"], ondelete="RESTRICT"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_agent_runs_org_created", "agent_runs", ["organization_id", "started_at"])
    op.create_table("agent_tool_calls",
        sa.Column("id", sa.UUID(), nullable=False), sa.Column("organization_id", sa.UUID(), nullable=False), sa.Column("agent_run_id", sa.UUID(), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False), sa.Column("tool_name", sa.String(80), nullable=False),
        sa.Column("input_json", sa.JSON(), nullable=False), sa.Column("output_json", sa.JSON(), nullable=True), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True), sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("agent_run_id", "step_number", name="uq_agent_tool_call_step"))


def downgrade() -> None:
    op.drop_table("agent_tool_calls")
    op.drop_index("ix_agent_runs_org_created", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index("ix_workflow_actions_org_created", table_name="workflow_actions")
    op.drop_table("workflow_actions")
    op.drop_table("workflow_step_executions")
    op.drop_index("ix_workflow_runs_org_status_created", table_name="workflow_runs")
    op.drop_table("workflow_runs")
    op.drop_table("workflow_definitions")
    op.drop_index("ix_m8_documents_org_status_created", table_name="m8_documents")
    op.drop_table("m8_documents")
    op.drop_index("ix_crm_leads_org_sync_status", table_name="crm_leads")
    op.drop_table("crm_leads")
