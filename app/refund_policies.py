from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

MAX_REFUND_PAISE = 1_000_000_000
BASELINE_VERSION = 1


class RefundPolicyVersion(Base):
    __tablename__ = "refund_policy_versions"
    __table_args__ = (
        CheckConstraint("version >= 2", name="refund_policy_version_number"),
        CheckConstraint(
            f"automatic_limit_paise BETWEEN 0 AND {MAX_REFUND_PAISE}",
            name="refund_policy_automatic_limit",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    automatic_limit_paise: Mapped[int] = mapped_column(BigInteger)
    change_note: Mapped[str] = mapped_column(String(280))
    published_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@dataclass(frozen=True)
class RefundRule:
    version: int
    automatic_limit_paise: int
    change_note: str
    published_at: datetime | None = None

    @property
    def rule_id(self) -> str:
        return f"refund_draft_inr_v{self.version}"

    def requires_review(self, amount_paise: int) -> bool:
        return amount_paise > self.automatic_limit_paise


# Existing workspaces and new workspaces start with this permanent version.
BASELINE_REFUND_RULE = RefundRule(BASELINE_VERSION, 100_000, "Initial workspace policy")


def to_rule(row: RefundPolicyVersion) -> RefundRule:
    return RefundRule(row.version, row.automatic_limit_paise, row.change_note, row.published_at)


async def active_refund_rule(db, tenant_id: UUID) -> RefundRule:
    row = await db.scalar(select(RefundPolicyVersion).where(
        RefundPolicyVersion.tenant_id == tenant_id,
    ).order_by(RefundPolicyVersion.version.desc()).limit(1))
    return to_rule(row) if row else BASELINE_REFUND_RULE


async def refund_rule_at(db, tenant_id: UUID, version: int) -> RefundRule | None:
    if version == BASELINE_VERSION:
        return BASELINE_REFUND_RULE
    row = await db.get(RefundPolicyVersion, (tenant_id, version))
    return to_rule(row) if row else None
