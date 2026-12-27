# Model gateway

See [Live model integration](LIVE_MODELS_VERIFICATION.md) for the current streaming interface, route verification command and pending live credential checks.

**Phase 6 status — Complete for the local functional scope.** Hosted provider and Langfuse connectivity still require verification with real credentials in the target deployment.

The local stack defaults to extractive answers and needs no provider or telemetry credentials. Hosted selection is opt-in. The following `.env` settings show an ordered two-provider route. Use model IDs with prices in the locked LiteLLM catalog and keys for each provider in the chain.

```dotenv
ANSWER_MODE=gateway
MODEL_ROUTES=["openai/gpt-4o-mini","gemini/gemini-2.5-flash"]
MODEL_MONTHLY_BUDGET_MICROUSD=5000000
MODEL_CACHE_TTL_SECONDS=300
```

Set `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `ANTHROPIC_API_KEY` for each configured route. `ANSWER_MODE=openai` still accepts `OPENAI_ANSWER_MODEL` and uses the same gateway with one OpenAI route. API keys belong in secrets configuration. Hosted providers receive only the screened question and screened passages needed for selection.

OpenRouter routes use `openrouter/<vendor>/<model>` and accept `OPENROUTER_API_KEY` or the compatibility alias `API_KEY`. The explicit OpenRouter key takes precedence. Supply `MODEL_PRICES` with each route's `input_per_token` and `output_per_token` in USD when the route is absent from the pinned catalog. Prices must be finite and nonnegative. Explicit zero prices support free routes. OpenRouter's reported usage cost takes precedence over the estimate when available.

OpenRouter requests require providers to support the requested parameters, including the response schema. See the [LiteLLM OpenRouter integration](https://docs.litellm.ai/docs/providers/openrouter) and [OpenRouter structured outputs](https://www.openrouter.ai/docs/guides/features/structured-outputs).

## Routing and caching

A rate-limited provider gets up to two retries with exponential backoff and jitter. The gateway honors Retry-After within the route's time allocation. Each remaining route receives a share of the remaining request deadline, so a slow first provider leaves time for fallback. Network and provider failures, truncated answers and invalid selections also advance routing. A provider safety refusal ends selection. If no route succeeds, the server returns redacted local excerpts.

Redis stores passage IDs for an exact match on the tenant and screened request, including the current evidence and route configuration. LexGuard rechecks access by retrieving current evidence before any lookup and validates cached IDs against that evidence. A Redis cache failure permits a separately budgeted request. Set `MODEL_CACHE_TTL_SECONDS=0` to disable the cache.

## Budget and usage

The UTC calendar-month default is $5 per tenant. Set `MODEL_MONTHLY_BUDGET_MICROUSD` to change it. Operators can set a tenant override in `tenants.model_budget_microusd`. A zero limit prevents new hosted attempts. The ledger is shared across API processes and survives Redis or API restarts.

Before every hosted attempt, PostgreSQL reserves an estimated ceiling from the locally bundled provider rates, the input text size, and the output token limit. Successful token usage replaces the hold with an estimated bill. An explicit provider 429 releases its hold. Unknown charges, including timeouts, missing usage and failed settlement, retain their reservation. Invoices can differ due to provider pricing tiers, discounts and other billing adjustments. Use provider billing controls for a billing-side cap.

Workspace admins can open **Model spending & performance** or read `GET /api/models/usage` for their tenant's UTC month, limit, settled cost and remaining holds. Divide the microusd API fields by 1,000,000 for dollars.

The same panel reads `GET /api/models/metrics` for the last 24 hours of gateway outcomes, attempt p95, time-to-first-token p95 and model counts. Cache hits and local fallbacks are counted separately from model attempts. Empty periods display no samples. Content-free dashboard events are retained for seven days by an hourly cleanup job. The dashboard is best effort when event storage is unavailable. The monthly spending ledger remains authoritative for estimated charges.

## Telemetry

- Set `OTLP_ENDPOINT` to an OTLP/HTTP base URL. LexGuard sends spans to `/v1/traces` and metrics to `/v1/metrics`. Use the duration histogram distributions to calculate p95 in your metrics backend.
- Set `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to send spans to Langfuse over OTLP/HTTP.
- `lexguard.model.ttft` measures time to the first nonempty streamed text delta observed on a completed attempt. Cache hits and local answers have no provider TTFT.
- Spans and metrics contain fixed operation names, route templates, model names, usage, cost, outcome and timing. Request content, authorization headers, evidence text and user identifiers stay outside telemetry.

The PostgreSQL dashboard and budget integration tests require `TEST_POSTGRES_URL` pointing to a disposable database upgraded to Alembic head. Offline fixtures exercise provider streams, routing and telemetry exports. A live provider or Langfuse deployment requires its own credentials.
