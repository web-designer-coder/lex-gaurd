"""Tenant model budget overrides and a durable monthly usage ledger."""

import sqlalchemy as sa
from alembic import op

revision = "0005_model_usage"
down_revision = "0004_approvals"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("model_budget_microusd", sa.BigInteger()))
    op.create_check_constraint(
        "tenant_model_budget_nonnegative", "tenants", "model_budget_microusd >= 0"
    )
    op.create_table(
        "model_usage_monthly",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("spent_microusd", sa.BigInteger(), nullable=False),
        sa.Column("held_microusd", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("spent_microusd >= 0 AND held_microusd >= 0"),
    )
    op.execute("REVOKE ALL ON model_usage_monthly FROM PUBLIC, readonly_agent")


def downgrade():
    op.drop_table("model_usage_monthly")
    op.drop_constraint("tenant_model_budget_nonnegative", "tenants", type_="check")
    op.drop_column("tenants", "model_budget_microusd")
