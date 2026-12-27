from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ShopifyOrder(Base):
    __tablename__ = "shopify_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "shop_domain", "external_id"),)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("business_orders.id"), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    shop_domain: Mapped[str] = mapped_column(String(255))
    shop_id: Mapped[str] = mapped_column(String(100))
    external_id: Mapped[str] = mapped_column(String(100))


class ShopifyRefund(Base):
    __tablename__ = "shopify_refund_executions"
    draft_id: Mapped[UUID] = mapped_column(ForeignKey("refund_drafts.id"), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("business_orders.id"), index=True)
    shop_domain: Mapped[str] = mapped_column(String(255))
    shop_id: Mapped[str] = mapped_column(String(100))
    api_version: Mapped[str] = mapped_column(String(7))
    payload: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    status: Mapped[str] = mapped_column(String(24), default="prepared")
    external_refund_id: Mapped[str | None] = mapped_column(String(100))
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
