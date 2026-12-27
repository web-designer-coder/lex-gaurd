from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint, false, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.refund_policies import BASELINE_VERSION


class Order(Base):
    __tablename__ = "business_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "reference"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    reference: Mapped[str] = mapped_column(String(80))
    total_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24))


class Ticket(Base):
    __tablename__ = "business_tickets"
    __table_args__ = (UniqueConstraint("tenant_id", "reference"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    reference: Mapped[str] = mapped_column(String(80))
    order_reference: Mapped[str] = mapped_column(String(80))
    subject: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(24))


class RefundPolicy(Base):
    __tablename__ = "business_refund_policies"
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    summary: Mapped[str] = mapped_column(String(1000))
    currency: Mapped[str] = mapped_column(String(3))


class RefundDraft(Base):
    __tablename__ = "refund_drafts"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_reference: Mapped[str] = mapped_column(String(80))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(40))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    policy_version: Mapped[int] = mapped_column(default=BASELINE_VERSION, server_default=str(BASELINE_VERSION))
    approval_required: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ToolReceipt(Base):
    __tablename__ = "tool_receipts"
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    args_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict | None] = mapped_column(JSONB)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    request_id: Mapped[UUID]
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    tool_name: Mapped[str] = mapped_column(String(80))
    args_hash: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(32))
    approval_task_id: Mapped[UUID | None]
    approval_state: Mapped[str | None] = mapped_column(String(16))
    policy_version: Mapped[int | None]
    latency_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
