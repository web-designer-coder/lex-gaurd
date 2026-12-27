# lex-gaurd

## LexGuard

See [Pilot operations](PILOT_OPERATIONS.md) for the Order 6 scorecard, bounded
load runs, scheduled checks and database snapshot verification.

See the [Shopify sandbox integration](SHOPIFY_INTEGRATION.md) for imported test orders, governed refund proposals and explicit external execution.

Permission-aware enterprise AI workspace. Phases 1–6 include identity, permission-filtered retrieval, scoped MCP tools, refund approvals, PII screening, and a metered model gateway. See [TOOLS.md](TOOLS.md) for the approval walkthrough and [MODEL_GATEWAY.md](MODEL_GATEWAY.md) for hosted model configuration.

## Run locally

Install Docker Desktop with the Linux engine and Python 3.12 or newer. From the repository root run

```powershell
python scripts/bootstrap.py
docker compose up --build -d
docker compose run --rm seed
docker compose run --rm knowledge-seed
docker compose run --rm business-seed
```

Open [http://localhost:5173](http://localhost:5173). Local account details are in `.local/credentials.json`. The bootstrap command generates random passwords and a JWT signing secret in ignored local files. It refuses to overwrite existing configuration. The seed command is explicit, idempotent and disabled outside development.

The knowledge seed indexes synthetic policy documents for the two workspaces. It downloads the local embedding and reranking models on first use and caches them in the `modelcache` volume. Sign in as the support agent to ask about refunds or as the Northstar admin to index a document. The workspace shows citations and supports text, Markdown and text-based PDF uploads for knowledge administrators.

Run the retrieval evaluation with `docker compose run --rm api python -m app.knowledge.evaluate`. See [RETRIEVAL.md](RETRIEVAL.md) for scope, configuration and evaluation results.

The scoped tool console uses the authenticated MCP gateway. See [TOOLS.md](TOOLS.md) for tool permissions, audit guarantees and client setup.

See [EVALUATIONS.md](EVALUATIONS.md) for the Phase 7 functional evaluation suite, CI gate and optional model judge.

The Phase 8 workspace includes a Trace Inspector and evaluation results panel for workspace admins. Follow the [demo walkthrough](FDE_DEMO.md), [local retrospective](POSTMORTEM.md) and [deployment notes](DEPLOYMENT_NOTES.md) for the handoff.

See [Phase 8 verification](PHASE8_VERIFICATION.md) for test results and remaining deployment checks.

See the [browser QA report](QA_REPORT.md) for the Playwright journeys, open findings and instructions for testing writes in a separate Docker Compose project.

Existing development installations can add Northstar's separate finance reviewer with `python scripts/add_demo_reviewer.py`, followed by `docker compose run --rm seed` and `docker compose run --rm knowledge-seed`. Fresh bootstrap includes the reviewer. Its randomly generated credentials are stored in `.local/credentials.json`. Northstar refund policy version 2 uses the same INR 1,000 approval threshold as the workflow.

Run `python scripts/smoke.py` to verify readiness, sign-in, session restoration and logout across two workspaces through the web proxy. The default host ports for PostgreSQL and Redis are 55432 and 56379. Set `DB_HOST_PORT` and `REDIS_HOST_PORT` and update the matching URLs in `.env` if those ports are occupied.

Run `python scripts/verify_workflows.py` for normal workspace, retrieval, tool and model dashboard flows through the web proxy. Add `--exercise-draft` to create and approve a synthetic refund draft in the local demo database. This leaves a draft and audit records. No payment is issued.

The API is available at [http://localhost:8000/docs](http://localhost:8000/docs). Readiness at `/health/ready` checks PostgreSQL, migration state and Redis. Use `docker compose logs api migrate web` to inspect startup failures. Stop the stack with `docker compose down`. Database data remains in the `pgdata` volume.

## Development

Install [uv](https://docs.astral.sh/uv/) and Node.js 22. With the database and Redis running through Compose, use the following commands in separate terminals

```powershell
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
cd frontend
npm ci
npm run dev
```

If the Compose API and web services are already running, stop those services first to free ports 8000 and 5173. The Vite development server proxies `/api` and `/health` to the local API. Use `http://localhost:5173` so the browser origin matches `PUBLIC_ORIGINS`.

```powershell
uv run ruff check .
uv run pytest -q
cd frontend
npm run build
```

The PostgreSQL integration tests run when `TEST_POSTGRES_URL` is set to a migrated, dedicated test database. CI starts pgvector PostgreSQL, applies migrations, runs the tests and evaluates the seeded corpus with the real local models. Identity unit tests use isolated SQLite and a Redis test double.

## Identity and SSO

Local sign-in verifies an Argon2 password, creates a revocable database session and sets an HttpOnly, SameSite cookie containing a short-lived signed JWT. Roles and tenant membership are resolved from the database. Login attempts are rate limited in Redis. Browser mutations require a trusted origin.

For an OIDC provider, configure `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_REDIRECT_URI`. Register the public callback URL ending in `/api/auth/sso/callback` with the provider. The issuer and JWKS URL must use HTTPS. Configure the first `PUBLIC_ORIGINS` entry as the public frontend origin. Browser SSO uses authorization code flow with PKCE and an explicitly provisioned issuer/subject link. The API also accepts validated RS256 bearer tokens from the configured issuer for linked users.

Provision a link for an existing active user from a trusted operator environment

```powershell
uv run python -m app.link_identity --workspace acme --email user@example.com --subject <provider-subject>
```

The provider integration requires real provider credentials and an actual login test. The local seed does not create external identity links.

## Deployment boundaries

Compose is a development environment. Its database owner is used by the API and migrations for local convenience. For deployment, provision separate migration and least-privilege runtime database identities, grant only the required table operations, restrict network access, terminate TLS, set `APP_ENV=production` and `COOKIE_SECURE=true`, and supply secrets through a secret manager. The `readonly_agent` role is created without login or identity-table access. Grant membership and narrow table privileges only to the future tool runtime when its business tables exist.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the current boundaries and roadmap.
