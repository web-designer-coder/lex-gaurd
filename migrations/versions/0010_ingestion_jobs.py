"""Persist ingestion requests for background processing."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_ingestion_jobs"
down_revision = "0009_refund_policy_versions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "knowledge_ingestion_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("external_key", sa.String(160), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", JSONB),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(240)),
        sa.Column("result", JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_knowledge_ingestion_jobs_tenant_id", "knowledge_ingestion_jobs", ["tenant_id"])
    op.create_index("ix_knowledge_ingestion_jobs_queue", "knowledge_ingestion_jobs", ["status", "created_at"])
    op.execute("REVOKE ALL ON knowledge_ingestion_jobs FROM PUBLIC, readonly_agent")


def downgrade():
    op.drop_table("knowledge_ingestion_jobs")
