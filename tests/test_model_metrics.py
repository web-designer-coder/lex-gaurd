import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import update

from app.db import Database, Tenant
from app.model_metrics import ModelEvent, ModelMetrics


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="Requires migrated PostgreSQL")
async def test_gateway_dashboard_aggregates_and_expires_samples():
    database = Database(os.environ["TEST_POSTGRES_URL"])
    try:
        async with database.sessions.begin() as session:
            tenant = Tenant(name="Metrics fixture", slug=f"metrics-{uuid4()}")
            session.add(tenant)
            await session.flush()
        metrics = ModelMetrics(database)
        await metrics.record(tenant.id, "openai/example", "completed", 100, 20)
        await metrics.record(tenant.id, "openai/example", "completed", 300, 40)
        await metrics.record(tenant.id, "", "cache_hit", 0)
        summary = await metrics.summary(tenant.id)
        assert summary["outcomes"] == {"completed": 2, "cache_hit": 1}
        assert summary["attempt_p95_ms"] == pytest.approx(290)
        assert summary["ttft_p95_ms"] == pytest.approx(39)
        assert summary["models"] == [{"model": "openai/example", "attempts": 2}]
        async with database.sessions.begin() as session:
            await session.execute(update(ModelEvent).where(ModelEvent.tenant_id == tenant.id)
                                  .values(created_at=datetime.now(UTC) - timedelta(days=8)))
        await metrics.prune()
        assert (await metrics.summary(tenant.id))["outcomes"] == {}
    finally:
        await database.engine.dispose()


async def test_event_recording_is_optional():
    from app.model_gateway import ModelGateway

    gateway = ModelGateway.__new__(ModelGateway)
    gateway.metrics = AsyncMock()
    tenant = uuid4()
    await gateway.record_event(tenant, "model", "completed", 12, 3)
    gateway.metrics.record.assert_awaited_once_with(tenant, "model", "completed", 12, 3)


async def test_slow_first_route_leaves_time_for_fallback():
    from app.config import Settings
    from app.model_gateway import Completion, ModelGateway, ModelRate
    from app.telemetry import Telemetry

    settings = Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32,
                        answer_mode="gateway", model_routes=["openai/first", "gemini/second"],
                        openai_api_key="fixture", gemini_api_key="fixture",
                        model_timeout_seconds=1, model_cache_ttl_seconds=0)
    calls = []

    async def complete(model, *args):
        calls.append(model)
        if model == "openai/first":
            await asyncio.sleep(2)
        return Completion('{"passage_ids":["S1.1"]}', "stop", 5, 10, 5)

    provider = SimpleNamespace(rate=lambda _: ModelRate(Decimal("0.000001"), Decimal("0.000002")),
                               complete=complete)
    budget = SimpleNamespace(reserve=AsyncMock(return_value=object()), settle=AsyncMock())
    telemetry = Telemetry(settings)
    try:
        gateway = ModelGateway(settings, None, budget, telemetry, provider)
        assert await gateway.choose(uuid4(), "question", {"S1.1": "answer"}) == ["S1.1"]
        assert calls == ["openai/first", "gemini/second"]
    finally:
        telemetry.close()


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="Requires migrated PostgreSQL")
async def test_gateway_records_dashboard_and_spending():
    from app.config import Settings
    from app.model_budget import ModelBudget
    from app.model_gateway import Completion, ModelGateway, ModelRate
    from app.telemetry import Telemetry

    class Cache:
        def __init__(self):
            self.values = {}

        async def get(self, key):
            return self.values.get(key)

        async def set(self, key, value, ex):
            self.values[key] = value

    settings = Settings(database_url=os.environ["TEST_POSTGRES_URL"], jwt_secret="x" * 32,
                        answer_mode="gateway", model_routes=["openai/example"],
                        openai_api_key="fixture")
    database = Database(os.environ["TEST_POSTGRES_URL"])
    telemetry = Telemetry(settings)
    try:
        async with database.sessions.begin() as session:
            tenant = Tenant(name="Gateway fixture", slug=f"gateway-{uuid4()}")
            session.add(tenant)
            await session.flush()
        provider = SimpleNamespace(
            rate=lambda _: ModelRate(Decimal("0.000001"), Decimal("0.000002")),
            complete=AsyncMock(return_value=Completion('{"passage_ids":["S1.1"]}', "stop", 12, 10, 5)),
        )
        budget = ModelBudget(database, settings.model_monthly_budget_microusd)
        metrics = ModelMetrics(database)
        gateway = ModelGateway(settings, Cache(), budget, telemetry, provider, metrics)
        for _ in range(2):
            assert await gateway.choose(tenant.id, "question", {"S1.1": "answer"}) == ["S1.1"]
        summary = await metrics.summary(tenant.id)
        assert summary["outcomes"] == {"completed": 1, "cache_hit": 1}
        assert summary["ttft_p95_ms"] == 12
        assert (await budget.usage(tenant.id))["spent_microusd"] == 20
        provider.complete.assert_awaited_once()
    finally:
        telemetry.close()
        await database.engine.dispose()
