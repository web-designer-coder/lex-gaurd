from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.refund_policies import BASELINE_VERSION


class ApprovalTask(Base):
    __tablename__ = "approval_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "idempotency_key"],
            ["tool_receipts.tenant_id", "tool_receipts.idempotency_key"],
        ),
        UniqueConstraint("tenant_id", "idempotency_key"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    requester_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    request_id: Mapped[UUID]
    idempotency_key: Mapped[str] = mapped_column(String(128))
    policy_rule: Mapped[str] = mapped_column(String(80))
    policy_version: Mapped[int] = mapped_column(default=BASELINE_VERSION, server_default=str(BASELINE_VERSION))
    proposed_args: Mapped[dict] = mapped_column(JSONB)
    edited_args: Mapped[dict | None] = mapped_column(JSONB)
    checkpoint: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
