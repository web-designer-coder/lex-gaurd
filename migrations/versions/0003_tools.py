"""Scoped business tools, idempotency receipts and immutable audit records."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_tools"
down_revision = "0002_knowledge"
branch_labels = None
depends_on = None


def tenant_column(*, primary_key=False):
    return sa.Column(
        "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), primary_key=primary_key, nullable=False
    )


def upgrade():
    op.create_table(
        "business_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("reference", sa.String(80), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.UniqueConstraint("tenant_id", "reference"),
        sa.CheckConstraint("total_paise > 0"),
    )
    op.create_table(
        "business_tickets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("reference", sa.String(80), nullable=False),
        sa.Column("order_reference", sa.String(80), nullable=False),
        sa.Column("subject", sa.String(240), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.UniqueConstraint("tenant_id", "reference"),
        sa.CheckConstraint("status IN ('open', 'in_progress', 'resolved')"),
    )
    op.create_table(
        "business_refund_policies",
        tenant_column(primary_key=True),
        sa.Column("summary", sa.String(1000), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
    )
    op.create_table(
        "refund_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("order_reference", sa.String(80), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount_paise > 0"),
    )
    op.create_table(
        "tool_receipts",
        tenant_column(primary_key=True),
        sa.Column("idempotency_key", sa.String(128), primary_key=True),
        sa.Column("args_hash", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB()),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        tenant_column(),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("tool_name", sa.String(80), nullable=False),
        sa.Column("args_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    for table in ("business_orders", "business_tickets", "refund_drafts", "audit_logs"):
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
    for table in ("business_orders", "business_tickets", "business_refund_policies"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON {table} TO readonly_agent")
        op.execute(f"""CREATE POLICY scoped_agent_read ON {table} FOR SELECT TO readonly_agent
            USING (tenant_id::text = current_setting('policyguard.tenant_id', true))""")
    op.execute("""CREATE FUNCTION reject_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'audit_logs is append-only'; END $$""")
    op.execute("""CREATE TRIGGER audit_logs_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation()""")
    op.execute("REVOKE ALL ON audit_logs, tool_receipts, refund_drafts FROM PUBLIC, readonly_agent")


def downgrade():
    op.drop_table("audit_logs")
    op.execute("DROP FUNCTION reject_audit_mutation()")
    for table in (
        "tool_receipts",
        "refund_drafts",
        "business_refund_policies",
        "business_tickets",
        "business_orders",
    ):
        op.drop_table(table)
