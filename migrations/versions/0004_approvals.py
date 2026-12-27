"""Durable refund approvals and audit correlation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_approvals"
down_revision = "0003_tools"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "approval_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("policy_rule", sa.String(80), nullable=False),
        sa.Column("proposed_args", JSONB, nullable=False),
        sa.Column("edited_args", JSONB(none_as_null=True)),
        sa.Column("checkpoint", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("result", JSONB(none_as_null=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "idempotency_key"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "idempotency_key"],
            ["tool_receipts.tenant_id", "tool_receipts.idempotency_key"],
        ),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')"),
        sa.CheckConstraint(
            "(status = 'pending' AND reviewer_id IS NULL AND resolved_at IS NULL) "
            "OR (status <> 'pending' AND reviewer_id IS NOT NULL AND resolved_at IS NOT NULL)"
        ),
        sa.CheckConstraint("reviewer_id IS DISTINCT FROM requester_id"),
    )
    op.create_index("ix_approvals_inbox", "approval_tasks", ["tenant_id", "status", "created_at", "id"])
    op.add_column("audit_logs", sa.Column("approval_task_id", sa.Uuid()))
    op.add_column("audit_logs", sa.Column("approval_state", sa.String(16)))
    op.execute("REVOKE ALL ON approval_tasks FROM PUBLIC, readonly_agent")


def downgrade():
    op.drop_column("audit_logs", "approval_state")
    op.drop_column("audit_logs", "approval_task_id")
    op.drop_table("approval_tasks")
