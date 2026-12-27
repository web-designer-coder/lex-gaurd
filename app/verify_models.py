"""Operator-run live verification through retrieval, privacy and budget controls."""

import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from redis.asyncio import Redis
from sqlalchemy import select

from app.config import get_settings
from app.db import Database, Tenant, User
from app.diagnostics import configure_diagnostics
from app.knowledge.answers import answer
from app.knowledge.inference import Inference
from app.knowledge.retrieval import retrieve
from app.model_budget import ModelBudget
from app.model_gateway import LiteLLMProvider, ModelGateway, ProviderFailure
from app.model_metrics import ModelMetrics
from app.telemetry import Telemetry


class ObservedProvider(LiteLLMProvider):
    def __init__(self, settings):
        super().__init__(settings)
        self.attempts = []

    async def complete(self, model, messages, max_tokens, timeout):
        try:
            result = await super().complete(model, messages, max_tokens, timeout)
        except ProviderFailure as exc:
            self.attempts.append({"model": model, "outcome": "failed", "http_status": exc.status})
            raise
        data = asdict(result)
        # Provider text can include sensitive evidence. Keep only numeric measurements.
        data.pop("text")
        self.attempts.append({"model": model, "outcome": "received", **data})
        return result


async def verify(args):
    settings = get_settings()
    if not settings.hosted_routes:
        return {"passed": False, "reason": "Configure ANSWER_MODE and provider routes and keys first."}
    database = Database(settings.database_url)
    redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    telemetry = Telemetry(settings)
    budget = ModelBudget(database, settings.model_monthly_budget_microusd)
    metrics = ModelMetrics(database)
    try:
        provider = ObservedProvider(settings)
        configure_diagnostics()
        async with database.sessions() as db:
            user = await db.scalar(select(User).join(Tenant).where(
                Tenant.slug == args.tenant, User.email == args.email.lower(), User.active.is_(True),
            ))
            if user is None:
                return {"passed": False, "reason": "Active workspace member not found."}
            tenant_id = user.tenant_id
            ranked = await retrieve(db, user, args.question, Inference(settings))
        routes = []
        for route in settings.hosted_routes:
            # Check every route without a cache hit or a successful fallback masking failure.
            isolated = settings.model_copy(update={
                "answer_mode": "gateway", "model_routes": [route], "model_cache_ttl_seconds": 0,
            })
            gateway = ModelGateway(isolated, redis, budget, telemetry, provider, metrics)
            before = await budget.usage(tenant_id)
            start = len(provider.attempts)
            result = await answer(args.question, ranked, isolated, tenant_id=tenant_id, gateway=gateway)
            after = await budget.usage(tenant_id)
            attempts = provider.attempts[start:]
            measured = any(
                type(attempt.get("prompt_tokens")) is int
                and type(attempt.get("completion_tokens")) is int
                and attempt.get("first_token_ms") is not None
                for attempt in attempts
            )
            routes.append({
                "model": route,
                "passed": (result.mode == "gateway" and result.status == "answered"
                           and bool(result.sources) and measured),
                "answer_status": result.status, "answer_mode": result.mode,
                "citation_count": len(result.sources), "attempts": attempts,
                "estimated_spend_delta_microusd": after["spent_microusd"] - before["spent_microusd"],
                "unsettled_delta_microusd": after["held_microusd"] - before["held_microusd"],
            })
        return {"passed": all(route["passed"] for route in routes), "routes": routes}
    finally:
        telemetry.close()
        await redis.aclose()
        await database.engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--email", required=True, help="Existing member whose document access is checked")
    parser.add_argument("--question", required=True, help="An answerable question about that member's documents")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = asyncio.run(verify(args))
    except Exception:
        # Settings and provider exceptions may contain credentials. Never echo them.
        report = {"passed": False, "reason": "Verification failed. Check configuration and service readiness."}
    report["created_at"] = datetime.now(UTC).isoformat()
    report["kind"] = "live_provider_verification"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
