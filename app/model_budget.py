"""Persistent tenant-scoped spending reservations, in integer USD micros."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, Tenant


class ModelUsage(Base):
    __tablename__ = "model_usage_monthly"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    month: Mapped[date] = mapped_column(primary_key=True)
    spent_microusd: Mapped[int] = mapped_column(BigInteger)
    held_microusd: Mapped[int] = mapped_column(BigInteger)


@dataclass(frozen=True)
class Reservation:
    tenant_id: UUID
    month: date
    amount: int


class ModelBudget:
    def __init__(self, database, default_limit: int):
        self.database = database
        self.default_limit = default_limit

    def limit(self, tenant: Tenant) -> int:
        return self.default_limit if tenant.model_budget_microusd is None else tenant.model_budget_microusd

    async def reserve(self, tenant_id: UUID, amount: int) -> Reservation | None:
        if amount <= 0:
            raise ValueError("A model reservation must be positive")
        month = datetime.now(UTC).date().replace(day=1)
        async with self.database.sessions.begin() as session:
            tenant = await session.scalar(
                select(Tenant).where(Tenant.id == tenant_id).with_for_update(read=True)
            )
            if tenant is None or self.limit(tenant) < amount:
                return None
            reserved = await session.scalar(
                insert(ModelUsage)
                .values(tenant_id=tenant_id, month=month, spent_microusd=0, held_microusd=amount)
                .on_conflict_do_update(
                    index_elements=[ModelUsage.tenant_id, ModelUsage.month],
                    set_={"held_microusd": ModelUsage.held_microusd + amount},
                    where=ModelUsage.spent_microusd + ModelUsage.held_microusd + amount
                    <= self.limit(tenant),
                )
                .returning(ModelUsage.held_microusd)
            )
        return Reservation(tenant_id, month, amount) if reserved is not None else None

    async def settle(self, reservation: Reservation, actual: int):
        if actual < 0:
            raise ValueError("Model spend cannot be negative")
        async with self.database.sessions.begin() as session:
            await session.execute(
                update(ModelUsage).where(
                    ModelUsage.tenant_id == reservation.tenant_id,
                    ModelUsage.month == reservation.month,
                ).values(
                    spent_microusd=ModelUsage.spent_microusd + actual,
                    held_microusd=ModelUsage.held_microusd - reservation.amount,
                )
            )

    async def usage(self, tenant_id: UUID) -> dict:
        month = datetime.now(UTC).date().replace(day=1)
        async with self.database.sessions() as session:
            tenant = await session.get(Tenant, tenant_id)
            usage = await session.get(ModelUsage, (tenant_id, month))
            return {
                "month": month, "budget_microusd": self.limit(tenant),
                "spent_microusd": usage.spent_microusd if usage else 0,
                "held_microusd": usage.held_microusd if usage else 0,
            }
