# Architecture

## Phase 1

The browser serves a React workspace and sends same-origin requests through Nginx in Compose. FastAPI resolves the session against PostgreSQL and reads the current user's tenant, roles and groups. Redis stores expiring login-attempt counters. Alembic owns schema changes. The PostgreSQL image includes pgvector, enabled by the knowledge migration.

The login cookie is HttpOnly and signed. A database session record enables revocation. Passwords are hashed with Argon2. The API checks browser mutation origins and never includes passwords in its response contracts. Optional OIDC uses explicitly linked identities and validates issuer and audience for bearer tokens.

The Wave Field is a decorative WebGL canvas loaded separately from the main interface. Pointer movement parts the lines and clicks create a decaying ripple. Reduced-motion users receive a static SVG without mounting WebGL.

## Data ownership

- `tenants` identifies a workspace.
- `users` belongs to one tenant and holds current roles and groups.
- `identity_links` maps an external issuer and subject to an existing user.
- `login_sessions` records expiration and revocation.
- `readonly_agent` has schema usage only in Phase 1. Future business migrations grant access to approved tables.

## Operational boundaries

The local stack has one PostgreSQL instance, Redis, an API and a web reverse proxy. Migration runs before the API starts. Readiness checks dependencies and the migration table. API request logs include a generated request ID, a route template, status and duration. Proxy access logs retain status, bytes sent and duration.

For production, separate runtime and migration database privileges, use TLS and managed secrets, set backup and restore procedures, and protect the identity provider configuration. The local database owner is not a production runtime role.

## Next phases

Phase 7 adds the functional evaluation gate. Phase 8 completes the workspace views and local handoff.

## Phase 2

Knowledge administrators ingest versioned documents. Chunks carry explicit tenant and role/group access metadata, a 384-dimensional embedding, token counts and a generated PostgreSQL text-search vector. A new version atomically retires the previous version from search. The retrieval SQL materializes the authorized current corpus before computing cosine distance and BM25. Reciprocal rank fusion feeds a local cross-encoder. Answers cite only selected authorized chunks.

The default answer mode extracts evidence locally. The optional OpenAI mode selects passages from redacted, authorized excerpts. The API renders the selected passages with exact citations. See [RETRIEVAL.md](RETRIEVAL.md) for limitations and operational details.

## Phase 3

FastMCP exposes a stateless authenticated endpoint over a shared tool gateway. Read operations assume the `readonly_agent` role with tenant-scoped PostgreSQL row-level security. Explicit write tools use transactional idempotency receipts. Audit records are append-only at the database level. The web console invokes the same gateway and exposes tenant audit metadata to administrators. Refund drafts do not issue payments. See [TOOLS.md](TOOLS.md) for operational boundaries.

## Phase 4

The deterministic refund graph uses a LangGraph interrupt for drafts above 100,000 paise. Each pending task stores its checkpoint and proposed arguments in PostgreSQL. The task ID is the thread ID. Review decisions are authenticated API requests and resume that thread.

The graph has no business side effects. A PostgreSQL row lock serializes each task's decisions. An approved draft, the terminal checkpoint, receipt updates and the audit row commit together. If revalidation or a write fails, the task stays pending with its previous checkpoint. Redis rate-limits reviewer mutations. The browser inbox uses the same tenant authorization as the API.

## Phase 5

The answer service screens authorized chunks for known instruction and role markers before selecting evidence. Hosted requests carry redacted text and expose no tool definitions. The model can select a passage ID, and the server checks it against the IDs supplied for that request before rendering its corresponding text. This limits what an instruction inside a passage can do even when the screening rule misses it. Passage relevance still depends on retrieval and selection quality.

Presidio uses a bundled local English model. The hosted answer path screens the question and evidence, and MCP screens free-text policy summaries and ticket subjects before delivery. A failure in privacy screening stops delivery. Document storage, local retrieval, and direct source views remain governed by the existing tenant and ACL checks.

Request diagnostics omit payloads, raw paths, client IPs and exception values. Dependency warnings and errors retain the dependency name and severity. Nginx's raw request error log is disabled. Refund graph runs keep LangSmith tracing off. Audit records continue to store structured outcome metadata and argument digests.

The security regression tests cover suspicious retrieved content, synthetic PII, failed redaction, invalid hosted selections, and request logging. PostgreSQL cases exercise the authenticated MCP path and Phase 4 approval rules.

## Phase 6

Status — Complete for the local functional scope. Live hosted-provider and Langfuse connectivity remain deployment checks.

LiteLLM streams structured passage selections across the configured provider chain. LexGuard handles 429 backoff, fallback and validation at the application boundary. The Redis response cache retains only validated selections and requires an exact match on the tenant and screened request. Retrieval and ACL checks run before cache lookup.

The monthly PostgreSQL ledger atomically reserves estimated spend per tenant and settles known provider usage in USD micros. Reservations with uncertain charges remain held. OpenTelemetry exports request and model latency histograms, cache counts and cost counters to an optional OTLP receiver. An optional Langfuse exporter receives spans with model, timing, outcome and cost attributes. See [MODEL_GATEWAY.md](MODEL_GATEWAY.md) for setup and accounting details.

The workspace's model panel shows the monthly ledger and a 24-hour summary of recorded gateway outcomes, model counts and latency percentiles. Dashboard events expire after seven days.

## Phase 7

The versioned functional suite runs deterministic checks against answer grounding, output schemas, tool contracts and refund decisions. CI publishes JSON reports. An optional hosted judge can score grounding cases. See [EVALUATIONS.md](EVALUATIONS.md) for scope and configuration.

## Phase 8

The public site and login share the responsive Wave Field with a static reduced-motion fallback. The workspace connects knowledge, tools, approvals, model spending, traces and evaluation results.

The Trace Inspector captures actual operation spans for web knowledge queries and tool invocations. Redis retains up to 50 recent traces per workspace for up to 24 hours. Capture is best effort and excludes question and document text. The evaluation panel runs the bundled deterministic suite and stores the latest report in Redis for seven days.

See [FDE_DEMO.md](FDE_DEMO.md), [POSTMORTEM.md](POSTMORTEM.md) and [DEPLOYMENT_NOTES.md](DEPLOYMENT_NOTES.md) for the handoff.
