"""Bounded workspace operation traces for the local inspector."""

import asyncio
import json
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from time import perf_counter, time_ns

from opentelemetry import trace
from redis.exceptions import RedisError

TRACE_LIMIT = 50
TRACE_TTL = 86400
_spans: ContextVar[list | None] = ContextVar("workspace_trace_spans", default=None)
ATTRIBUTES = frozenset({
    "gen_ai.provider.name", "gen_ai.request.model", "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens", "lexguard.model.ttft_ms", "lexguard.model.cost_usd",
    "lexguard.model.outcome", "lexguard.routing.outcome",
})


def record_span(name, span, parent, started_ns, duration_ms):
    spans = _spans.get()
    if spans is None or len(spans) >= 64:
        return
    context = span.get_span_context()
    if not context.is_valid:
        return
    spans.append({
        "name": name, "span_id": f"{context.span_id:016x}",
        "parent_id": f"{parent.span_id:016x}" if parent.is_valid else None,
        "trace_id": f"{context.trace_id:032x}", "started_ns": started_ns,
        "duration_ms": round(duration_ms, 2),
        "attributes": {k: v for k, v in (getattr(span, "attributes", None) or {}).items()
                       if k in ATTRIBUTES},
    })


def trace_key(tenant_id):
    return f"lexguard:workspace-traces:{tenant_id}"


@asynccontextmanager
async def capture_trace(telemetry, redis, tenant_id, operation):
    spans = []
    token = _spans.set(spans)
    started = perf_counter()
    outcome = "completed"
    try:
        with telemetry.span(operation):
            yield
    except BaseException:
        outcome = "error"
        raise
    finally:
        _spans.reset(token)
        if spans:
            trace_id = spans[-1]["trace_id"]
            ordered = sorted(spans, key=lambda item: item["started_ns"])
            origin = ordered[0]["started_ns"]
            for item in ordered:
                item["offset_ms"] = round((item.pop("started_ns") - origin) / 1_000_000, 2)
                item.pop("trace_id", None)
            item = {"id": trace_id, "operation": operation, "outcome": outcome,
                    "created_at": datetime.now(UTC).isoformat(),
                    "duration_ms": round((perf_counter() - started) * 1000, 2), "spans": ordered}
            try:
                async with asyncio.timeout(2):
                    async with redis.pipeline(transaction=True) as pipe:
                        pipe.lpush(trace_key(tenant_id), json.dumps(item))
                        pipe.ltrim(trace_key(tenant_id), 0, TRACE_LIMIT - 1)
                        pipe.expire(trace_key(tenant_id), TRACE_TTL)
                        await pipe.execute()
            except (RedisError, TimeoutError):
                pass


async def recent_traces(redis, tenant_id):
    rows = await redis.lrange(trace_key(tenant_id), 0, TRACE_LIMIT - 1)
    cutoff = datetime.now(UTC) - timedelta(seconds=TRACE_TTL)
    return [entry for raw in rows if (entry := json.loads(raw))
            and datetime.fromisoformat(entry["created_at"]) >= cutoff]


def span_start():
    return trace.get_current_span().get_span_context(), time_ns(), perf_counter()
