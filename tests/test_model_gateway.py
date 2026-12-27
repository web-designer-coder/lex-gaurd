import json
import os
from asyncio import gather
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from openai import AsyncOpenAI
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from redis.exceptions import ConnectionError as RedisConnectionError

from app.config import Settings
from app.db import Database, Tenant
from app.model_budget import ModelBudget
from app.model_gateway import Completion, LiteLLMProvider, ModelGateway, ModelRate, ProviderFailure
from app.telemetry import Telemetry

PRICE = ModelRate(Decimal("0.000001"), Decimal("0.000002"))
PASSAGES = {"S1.1": "Returns are accepted for 30 days."}


def test_openrouter_key_alias_and_configured_zero_price():
    settings = Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32,
                        API_KEY="fixture-router", answer_mode="gateway",
                        model_routes=["openrouter/example/free"],
                        model_prices={"openrouter/example/free": {
                            "input_per_token": "0", "output_per_token": "0",
                        }})
    assert settings.provider_keys["openrouter"] == "fixture-router"
    provider = LiteLLMProvider(settings)
    assert provider.rate("openrouter/example/free").micros(100, 20) == 0
    assert "fixture-router" not in repr(settings)


async def test_openrouter_stream_uses_strict_routing_and_reported_cost():
    class Stream:
        async def __aiter__(self):
            yield Item(choices=[Item(finish_reason="stop", delta=Item(content='{"passage_ids":["S1.1"]}'))])
            yield Item(choices=[], usage=Item(prompt_tokens=100, completion_tokens=20, cost=0.000123))

        async def aclose(self):
            pass

    adapter = LiteLLMProvider.__new__(LiteLLMProvider)
    adapter.sdk = Item(acompletion=AsyncMock(return_value=Stream()))
    adapter.keys = {"openrouter": "fixture-router"}
    result = await adapter.complete("openrouter/example/model", [], 128, 10)
    assert adapter.sdk.acompletion.await_args.kwargs["extra_body"]["provider"]["require_parameters"]
    assert result.reported_cost_microusd == 123


def config():
    return Settings(
        database_url="sqlite+aiosqlite://", jwt_secret="x" * 32, answer_mode="gateway",
        model_routes=["openai/gpt-4o-mini", "gemini/gemini-2.5-flash"],
        openai_api_key="fixture-openai-key", gemini_api_key="fixture-gemini-key",
    )


class MemoryCache:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex):
        assert ex > 0
        self.data[key] = value


@pytest.fixture
def gateway_fixture():
    settings = config()
    telemetry = Telemetry(settings)
    exporter = InMemorySpanExporter()
    telemetry.traces.add_span_processor(SimpleSpanProcessor(exporter))
    budget = Item(reserve=AsyncMock(return_value=object()), settle=AsyncMock())
    provider = Item(rate=lambda model: PRICE, complete=AsyncMock())
    gateway = ModelGateway(settings, MemoryCache(), budget, telemetry, provider)
    try:
        yield gateway, provider, budget, exporter
    finally:
        telemetry.close()


async def test_429_backoff_fallback_cache_and_payload_free_trace(gateway_fixture, monkeypatch):
    gateway, provider, budget, exporter = gateway_fixture
    sleep = AsyncMock()
    monkeypatch.setattr("app.model_gateway.asyncio.sleep", sleep)
    monkeypatch.setattr("app.model_gateway.random.uniform", lambda start, end: 0)
    provider.complete.side_effect = [
        ProviderFailure(429, 0.4), ProviderFailure(429), ProviderFailure(429),
        Completion('{"passage_ids":["S1.1"]}', "stop", 25.0, 100, 20),
    ]
    tenant = uuid4()
    question = "Find the return window for fixture@example.invalid"
    assert await gateway.choose(tenant, question, PASSAGES) == ["S1.1"]
    assert [call.args[0] for call in sleep.await_args_list] == [0.4, 0.5]
    assert [call.args[0] for call in provider.complete.await_args_list] == [
        *([gateway.settings.model_routes[0]] * 3), gateway.settings.model_routes[1],
    ]
    assert [call.args[1] for call in budget.settle.await_args_list] == [0, 0, 0, 140]
    assert await gateway.choose(tenant, question, PASSAGES) == ["S1.1"]
    assert provider.complete.await_count == 4
    assert all("fixture" not in value for value in gateway.redis.data.values())
    spans = exporter.get_finished_spans()
    assert all(question not in str(span.attributes) for span in spans)
    attempts = [span for span in spans if span.name == "model.attempt"]
    assert attempts[-1].attributes["lexguard.model.ttft_ms"] == 25.0
    assert attempts[-1].attributes["lexguard.model.cost_usd"] == 0.00014


async def test_cache_is_scoped_to_tenant_and_current_evidence(gateway_fixture):
    gateway, provider, budget, _ = gateway_fixture
    provider.complete.return_value = Completion('{"passage_ids":["S1.1"]}', "stop", 5, 8, 4)
    one, two = uuid4(), uuid4()
    assert await gateway.choose(one, "Returns", PASSAGES) == ["S1.1"]
    assert await gateway.choose(two, "Returns", PASSAGES) == ["S1.1"]
    assert await gateway.choose(one, "Returns", {"S1.1": "A different authorized result."}) == ["S1.1"]
    assert provider.complete.await_count == 3
    assert budget.reserve.await_count == 3


async def test_budget_denial_blocks_all_provider_calls(gateway_fixture):
    gateway, provider, budget, _ = gateway_fixture
    budget.reserve.return_value = None
    assert await gateway.choose(uuid4(), "Returns", PASSAGES) is None
    provider.complete.assert_not_awaited()


@pytest.mark.parametrize("payload,finish", [
    ('{"passage_ids":["S99.1"]}', "stop"),
    ('{"passage_ids":["S1.1","S1.1"]}', "stop"),
    ('{"passage_ids":["S1.1"],"text":"untrusted"}', "stop"),
    ('{"passage_ids":["S1.1"]}', "tool_calls"),
])
async def test_invalid_selection_never_enters_cache(gateway_fixture, payload, finish):
    gateway, provider, budget, _ = gateway_fixture
    provider.complete.return_value = Completion(payload, finish, 1, None, None)
    assert await gateway.choose(uuid4(), "Returns", PASSAGES) is None
    assert not gateway.redis.data
    # Unknown usage keeps the durable hold in place.
    budget.settle.assert_not_awaited()


async def test_refusal_stops_routing_even_if_cache_is_unavailable(gateway_fixture):
    gateway, provider, _, _ = gateway_fixture
    gateway.redis.get = AsyncMock(side_effect=RedisConnectionError())
    gateway.redis.set = AsyncMock(side_effect=RedisConnectionError())
    provider.complete.return_value = Completion("", "content_filter", None, 50, 0)
    assert await gateway.choose(uuid4(), "Returns", PASSAGES) == []
    assert provider.complete.await_count == 1


async def test_litellm_adapter_measures_text_delta_and_closes_stream():
    class Stream:
        closed = False

        async def __aiter__(self):
            yield Item(choices=[Item(finish_reason=None, delta=Item(content=None))])
            yield Item(choices=[Item(finish_reason="stop", delta=Item(content=json.dumps({"passage_ids": ["S1.1"]})))])
            yield Item(choices=[], usage=Item(prompt_tokens=90, completion_tokens=20))

        async def aclose(self):
            self.closed = True

    stream = Stream()
    adapter = LiteLLMProvider.__new__(LiteLLMProvider)
    adapter.sdk = Item(acompletion=AsyncMock(return_value=stream))
    adapter.keys = {"openai": "fixture-key"}
    result = await adapter.complete("openai/gpt-4o-mini", [{"role": "system", "content": "fixture"}], 128, 10)
    sent = adapter.sdk.acompletion.await_args.kwargs
    assert sent["stream"] and sent["no-log"] and sent["store"] is False
    assert sent["num_retries"] == 0 and "tools" not in sent
    assert stream.closed and result.first_token_ms is not None
    assert result.prompt_tokens == 90 and result.completion_tokens == 20


async def test_real_litellm_openai_route_parses_offline_sse(monkeypatch):
    wire = []

    def respond(request):
        wire.append(json.loads(request.content))
        common = {"id": "fixture", "model": "gpt-4o-mini", "object": "chat.completion.chunk", "created": 1}
        chunks = [
            {**common, "choices": [{"index": 0, "delta": {"role": "assistant", "content": '{"passage_ids":["S1.1"]}'}, "finish_reason": None}]},
            {**common, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {**common, "choices": [], "usage": {"prompt_tokens": 75, "completion_tokens": 11, "total_tokens": 86}},
        ]
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"},
            text="".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n",
        )

    adapter = LiteLLMProvider(config())
    real_completion = adapter.sdk.acompletion
    async with AsyncOpenAI(
        api_key="fixture-key", base_url="https://provider.invalid/v1", max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
    ) as client:
        async def intercept(**kwargs):
            return await real_completion(client=client, **kwargs)

        monkeypatch.setattr(adapter.sdk, "acompletion", intercept)
        result = await adapter.complete(
            "openai/gpt-4o-mini", [{"role": "user", "content": "Select an excerpt."}], 128, 5,
        )
    assert len(wire) == 1 and wire[0]["stream_options"]["include_usage"]
    assert "tools" not in wire[0]
    assert result.finish == "stop" and result.first_token_ms is not None
    assert (result.prompt_tokens, result.completion_tokens) == (75, 11)


def test_otlp_and_langfuse_receive_correct_signals():
    calls = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, self.headers, payload))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        telemetry = Telemetry(Settings(
            database_url="sqlite+aiosqlite://", jwt_secret="x" * 32,
            otlp_endpoint=f"http://127.0.0.1:{server.server_port}",
            langfuse_host=f"http://127.0.0.1:{server.server_port}",
            langfuse_public_key="fixture-public", langfuse_secret_key="fixture-secret",
        ))
        try:
            with telemetry.span("model.attempt") as span:
                span.set_attribute("lexguard.model.ttft_ms", 25.0)
            telemetry.first_token.record(25.0)
            assert telemetry.traces.force_flush()
            assert telemetry.metrics.force_flush()
        finally:
            telemetry.close()
            server.shutdown()
            thread.join()
    destinations = {url: (headers, payload) for url, headers, payload in calls}
    assert b"lexguard.model.ttft" in destinations["/v1/metrics"][1]
    assert b"model.attempt" in destinations["/v1/traces"][1]
    headers, payload = destinations["/api/public/otel/v1/traces"]
    assert headers["Authorization"].startswith("Basic ")
    assert b"fixture-secret" not in payload


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="Requires a migrated PostgreSQL test DB")
async def test_concurrent_tenant_budget_is_durable_and_isolated():
    url = os.environ["TEST_POSTGRES_URL"]
    database = Database(url)
    try:
        async with database.sessions.begin() as session:
            a = Tenant(name="Budget A", slug=f"budget-{uuid4()}", model_budget_microusd=10)
            b = Tenant(name="Budget B", slug=f"budget-{uuid4()}", model_budget_microusd=20)
            session.add_all([a, b])
            await session.flush()
        budget = ModelBudget(database, 100)
        results = await gather(*(budget.reserve(a.id, 6) for _ in range(3)))
        reservations = [result for result in results if result is not None]
        assert len(reservations) == 1
        assert await budget.reserve(b.id, 20) is not None
        await budget.settle(reservations[0], 4)
    finally:
        await database.engine.dispose()
    restarted = Database(url)
    try:
        budget = ModelBudget(restarted, 100)
        ledger = await budget.usage(a.id)
        assert ledger["held_microusd"] == 0 and ledger["spent_microusd"] == 4
        assert await budget.reserve(a.id, 7) is None
        assert await budget.reserve(a.id, 6) is not None
    finally:
        await restarted.engine.dispose()
