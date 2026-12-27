# Live model integration

OpenRouter connectivity is now verified using the backend API_KEY compatibility alias. The local route is openrouter/openrouter/free, selected for the account reported as free-tier. Both the operator verification and a signed-in Chromium workspace query returned cited hosted answers.

The operator run observed 212 prompt tokens, 199 completion tokens, first-token latency of approximately 2.73 seconds, a provider-reported cost of zero USD and no unsettled reservation. These are results for that request. The free router selects an available model dynamically, so future model choice, quality and latency can vary.

The OpenRouter upgrade passed all 62 backend tests with PostgreSQL enabled, Ruff and the opt-in live browser test. Offline tests ignore operator provider credentials and do not make billable calls.

The route, output limit, timeout and a zero-price snapshot from OpenRouter's model catalog are stored in the ignored local .env file. The key stays on the backend. No paid route has been enabled as a fallback.

## Implemented

- Ordered routes, retries, provider streams, fallback and workspace spending reservations use the existing model gateway.
- The workspace now consumes a streamed HTTP response. It shows retrieval and evidence-selection progress and displays the validated final answer with citations. Raw model JSON is buffered and validated before any answer is displayed.
- Administrators can see the configured mode and route order in Model spending & performance. Configuration alone does not imply successful provider connectivity.
- The operator verification command checks every configured route individually, with the response cache disabled. An unavailable model cannot pass through another model or a local fallback.
- Verification requires a cited answer and observed token usage and first-token timing. It reports estimated settled spending and outstanding reservations, with no keys, questions, source text or model response text.

## Configure locally

Set these entries in the ignored project .env file.

- ANSWER_MODE must be gateway.
- MODEL_ROUTES must be an ordered JSON array of provider/model IDs selected for this deployment.
- Configure OPENAI_API_KEY, ANTHROPIC_API_KEY or GEMINI_API_KEY for every provider used in the array.
- OpenRouter uses OPENROUTER_API_KEY or API_KEY. A per-route MODEL_PRICES snapshot supports catalog prices, including explicit zero prices for free routes.
- Configure MODEL_MONTHLY_BUDGET_MICROUSD, MODEL_TIMEOUT_SECONDS and MODEL_OUTPUT_TOKENS for the workload. Each route needs pricing from the pinned LiteLLM catalog or an explicit MODEL_PRICES snapshot.

Restart the API after changing configuration.

```powershell
docker compose up -d --force-recreate --no-deps api
```

Run the live verification with an existing member and an answerable question from that member's authorized documents. Replace each angle-bracket placeholder.

```powershell
docker compose exec -T api python -m app.verify_models --tenant "<workspace-code>" --email "<member-email>" --question "<answerable-policy-question>" --report /tmp/live-models.json
docker compose cp api:/tmp/live-models.json .local/live-model-verification.json
```

This command makes billable requests through the workspace budget. It checks each provider independently. Controlled automated tests exercise outages, 429 backoff and fallback without requiring a live outage. To verify the whole ordered chain in operation, submit a normal workspace question and inspect the trace, gateway activity and usage.

Prices and spending are estimates from the pinned provider catalog. Compare these with the provider's actual usage and invoice. A before/after workspace spending delta may include concurrent requests. Unknown usage or a timeout can retain a spending reservation and must not be treated as a free request.

## Verification results

- 15 of 15 Chromium journeys passed using the new streaming endpoint and local answers.
- 20 of 20 question checks passed across the three roles.
- 16 frontend tests passed, including fragmented UTF-8 streams, premature termination and session expiry.
- TypeScript, the production build and Ruff passed.
- All 60 backend tests passed with PostgreSQL enabled. They cover configuration access, sanitized stream errors, provider response parsing, 429 retries, route fallback, caching and budget isolation.
- The initial missing-configuration result has been superseded by a successful [live OpenRouter report](.local/openrouter-verification.json) and the opt-in [browser verification](frontend/browser/live-models.e2e.ts). The tests required gateway mode and rejected a local fallback.
- Paid provider charges, live provider outages and a paid fallback chain remain unverified. Controlled tests cover routing and failure behavior.

The earlier phase and QA reports describe previous test snapshots. This document records the live model upgrade.
