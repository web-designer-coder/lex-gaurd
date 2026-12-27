"""Store bounded-window model gateway measurements for the dashboard."""

import sqlalchemy as sa
from alembic import op

revision = "0006_model_events"
down_revision = "0005_model_usage"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "model_gateway_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.String(160), nullable=False),
        sa.Column("outcome", sa.String(40), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("ttft_ms", sa.Float()),
    )
    op.create_index("ix_model_events_tenant_time", "model_gateway_events", ["tenant_id", "created_at"])


def downgrade():
    op.drop_table("model_gateway_events")
