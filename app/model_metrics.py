"""Recent, content-free gateway measurements for the workspace dashboard."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Float, ForeignKey, String, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

WINDOW_HOURS = 24
RETENTION_DAYS = 7


class ModelEvent(Base):
    __tablename__ = "model_gateway_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    model: Mapped[str] = mapped_column(String(160))
    outcome: Mapped[str] = mapped_column(String(40))
    duration_ms: Mapped[float] = mapped_column(Float)
    ttft_ms: Mapped[float | None] = mapped_column(Float)


class ModelMetrics:
    def __init__(self, database):
        self.database = database

    async def record(self, tenant_id: UUID, model: str, outcome: str,
                     duration_ms: float, ttft_ms: float | None = None):
        now = datetime.now(UTC)
        async with self.database.sessions.begin() as session:
            session.add(ModelEvent(tenant_id=tenant_id, created_at=now, model=model,
                                   outcome=outcome, duration_ms=duration_ms, ttft_ms=ttft_ms))

    async def prune(self):
        async with self.database.sessions.begin() as session:
            await session.execute(delete(ModelEvent).where(
                ModelEvent.created_at < datetime.now(UTC) - timedelta(days=RETENTION_DAYS),
            ))

    async def summary(self, tenant_id: UUID) -> dict:
        since = datetime.now(UTC) - timedelta(hours=WINDOW_HOURS)
        scope = (ModelEvent.tenant_id == tenant_id, ModelEvent.created_at >= since)
        async with self.database.sessions() as session:
            rows = (await session.execute(select(
                ModelEvent.outcome, func.count(),
            ).where(*scope).group_by(ModelEvent.outcome))).all()
            duration, ttft = (await session.execute(select(
                func.percentile_cont(0.95).within_group(ModelEvent.duration_ms),
                func.percentile_cont(0.95).within_group(ModelEvent.ttft_ms),
            ).where(*scope, ModelEvent.model != ""))).one()
            models = (await session.execute(select(
                ModelEvent.model, func.count(),
            ).where(*scope, ModelEvent.model != "").group_by(ModelEvent.model)
              .order_by(func.count().desc(), ModelEvent.model).limit(10))).all()
        return {"window_hours": WINDOW_HOURS, "outcomes": dict(rows),
                "attempt_p95_ms": duration, "ttft_p95_ms": ttft,
                "models": [{"model": name, "attempts": count} for name, count in models]}
