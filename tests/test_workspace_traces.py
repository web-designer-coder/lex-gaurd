import json
from uuid import uuid4

from app.config import Settings
from app.telemetry import Telemetry
from app.trace_store import capture_trace, recent_traces, trace_key


class MemoryRedis:
    def __init__(self):
        self.rows = {}
        self.commands = []

    def pipeline(self, transaction=True):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def lpush(self, key, value):
        self.rows.setdefault(key, []).insert(0, value)

    def ltrim(self, key, start, end):
        self.rows[key] = self.rows[key][start:end + 1]

    def expire(self, key, seconds):
        self.commands.append((key, seconds))

    async def execute(self):
        return []

    async def lrange(self, key, start, end):
        return self.rows.get(key, [])[start:end + 1]


async def test_trace_records_nested_operation_spans():
    redis = MemoryRedis()
    tenant = uuid4()
    telemetry = Telemetry(Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32))
    try:
        async with capture_trace(telemetry, redis, tenant, "knowledge.query"):
            with telemetry.span("knowledge.retrieval"):
                with telemetry.span("knowledge.rerank"):
                    pass
        traces = await recent_traces(redis, tenant)
        assert len(traces) == 1
        trace = traces[0]
        assert trace["operation"] == "knowledge.query" and trace["outcome"] == "completed"
        spans = {span["name"]: span for span in trace["spans"]}
        assert spans["knowledge.rerank"]["parent_id"] == spans["knowledge.retrieval"]["span_id"]
        assert spans["knowledge.retrieval"]["parent_id"] == spans["knowledge.query"]["span_id"]
        assert redis.commands == [(trace_key(tenant), 86400)]
        assert json.dumps(trace)
    finally:
        telemetry.close()


async def test_trace_records_failed_operation():
    import pytest

    redis = MemoryRedis()
    tenant = uuid4()
    telemetry = Telemetry(Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32))
    try:
        with pytest.raises(ValueError):
            async with capture_trace(telemetry, redis, tenant, "tools.invoke"):
                raise ValueError("example")
        assert (await recent_traces(redis, tenant))[0]["outcome"] == "error"
    finally:
        telemetry.close()
