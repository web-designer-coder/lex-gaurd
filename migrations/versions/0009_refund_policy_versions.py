"""Publish append-only refund policies and record decision provenance."""

import sqlalchemy as sa
from alembic import op

revision = "0009_refund_policy_versions"
down_revision = "0008_workspace_invitations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "refund_policy_versions",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("automatic_limit_paise", sa.BigInteger(), nullable=False),
        sa.Column("change_note", sa.String(280), nullable=False),
        sa.Column("published_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("version >= 2", name="refund_policy_version_number"),
        sa.CheckConstraint(
            "automatic_limit_paise BETWEEN 0 AND 1000000000", name="refund_policy_automatic_limit",
        ),
    )
    op.execute("""CREATE FUNCTION reject_refund_policy_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Refund policy versions are append-only'; END $$""")
    op.execute("""CREATE TRIGGER refund_policy_versions_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON refund_policy_versions FOR EACH STATEMENT EXECUTE FUNCTION reject_refund_policy_mutation()""")
    op.execute("REVOKE ALL ON refund_policy_versions FROM PUBLIC, readonly_agent")
    for table in ("approval_tasks", "refund_drafts"):
        op.add_column(table, sa.Column("policy_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("refund_drafts", sa.Column(
        "approval_required", sa.Boolean(), nullable=False, server_default=sa.false(),
    ))
    op.execute("""UPDATE refund_drafts AS draft SET approval_required = true
        WHERE draft.amount_paise > 100000 OR EXISTS (
            SELECT 1 FROM approval_tasks AS task
            WHERE task.tenant_id = draft.tenant_id AND task.status = 'approved'
              AND task.result ->> 'draft_id' = draft.id::text
        )""")
    op.add_column("audit_logs", sa.Column("policy_version", sa.Integer()))


def downgrade():
    op.drop_column("audit_logs", "policy_version")
    op.drop_column("refund_drafts", "approval_required")
    op.drop_column("refund_drafts", "policy_version")
    op.drop_column("approval_tasks", "policy_version")
    op.drop_table("refund_policy_versions")
    op.execute("DROP FUNCTION reject_refund_policy_mutation()")
