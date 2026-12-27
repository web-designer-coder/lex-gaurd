"""Persist imported Shopify test orders and refund dispatch intents."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007_shopify"
down_revision = "0006_model_events"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "shopify_orders",
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("business_orders.id"), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("shop_domain", sa.String(255), nullable=False),
        sa.Column("shop_id", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(100), nullable=False),
        sa.UniqueConstraint("tenant_id", "shop_domain", "external_id"),
    )
    op.create_index("ix_shopify_orders_tenant_id", "shopify_orders", ["tenant_id"])
    op.create_table(
        "shopify_refund_executions",
        sa.Column("draft_id", sa.Uuid(), sa.ForeignKey("refund_drafts.id"), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("business_orders.id"), nullable=False),
        sa.Column("shop_domain", sa.String(255), nullable=False),
        sa.Column("shop_id", sa.String(100), nullable=False),
        sa.Column("api_version", sa.String(7), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("external_refund_id", sa.String(100)),
        sa.Column("error_code", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_shopify_refund_executions_tenant_id", "shopify_refund_executions", ["tenant_id"])
    op.create_index("ix_shopify_refund_executions_order_id", "shopify_refund_executions", ["order_id"])


def downgrade():
    op.drop_table("shopify_refund_executions")
    op.drop_table("shopify_orders")
