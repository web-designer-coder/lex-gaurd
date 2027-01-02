# LexGuard

An enterprise AI workspace for cited knowledge answers, business tools, refund approvals and Shopify sandbox workflows.

## Live demo

- [Open LexGuard](https://lexguard-t902.onrender.com/)
- [Check deployment readiness](https://lexguard-t902.onrender.com/health/ready)
- Select **Login → Create a workspace** to try organization setup, document indexing, cited Q&A and refund policy settings with sample data.
- The demo runs on Render with Neon PostgreSQL and Upstash Redis. The first request after inactivity may take longer.
- Knowledge answers use local extractive mode. Shopify is scoped to the configured development-store workspace. Hosted model routing and SSO require additional configuration.

## Features

- Self-service company registration and team invitations
- Company document ingestion, versioning and cited answers
- Business tools for orders, tickets and refund drafts
- Human approval workflows and configurable refund policies
- Shopify development-store order imports and test refunds
- Hosted model routing through LiteLLM, including OpenRouter
- Model usage, latency, traces and evaluation dashboards
- Answer quality guardrails for cited quotes, duplicate claims and response length
- Responsive, section-based workspace navigation

## LexGuard Support connector

The [free Agensi skill](https://www.agensi.io/skills/lexguard-support) connects Codex to a LexGuard deployment you operate. Look up orders, search or update tickets, read the active refund rule, submit a confirmed refund proposal, and check its approval status. LexGuard enforces workspace permissions. A separate eligible reviewer handles proposals that require review in the web app. Approval creates a draft, and the connector does not issue payments.

### Set up the connector

1. Follow the [Windows installation guide](skills/lexguard-support/INSTALL.md) to start LexGuard and set up a workspace account. The verified client is Codex CLI 0.148.0 on Windows.
2. From the repository root, run `uv sync --frozen`. Check your connection using your workspace code and email. Enter your password at the local prompt.

```powershell
uv run python -m app.connector_doctor --tenant "<workspace-code>" --email "<your-email>"
uv run python -m app.connect_codex --tenant "<workspace-code>" --email "<your-email>" --check
```

3. For Agensi delivery, add the skill to your Agensi library and configure the Agensi connection in Codex. Start Codex with the command below to add the LexGuard connection to the same session. Once Codex starts, load the skill and ask it to read the active refund rule.

```powershell
uv run python -m app.connect_codex --tenant "<workspace-code>" --email "<your-email>"
```

The [connection guide](skills/lexguard-support/CONNECT.md) covers custom endpoints and troubleshooting. Use the [sample workflow](skills/lexguard-support/WALKTHROUGH.md) to try a refund proposal, independent review, and a status check with development data.

### Build and verify the package

Run `python scripts/build_connector_zip.py` to build the five-file package under `.local/releases`. The package includes [SKILL.md](skills/lexguard-support/SKILL.md), the setup guides, and the [Codex configuration example](skills/lexguard-support/codex-mcp.example.toml).

The packaged skill was tested in Codex with scripted model responses, real LexGuard MCP calls, and isolated development accounts. The test covered confirmation, reviewer edits and rejection, retry safety, workspace isolation, and session revocation. The Agensi install path still needs a buyer-side test.

## Technology and engineering stack

### AI and RAG
- Retrieval-Augmented Generation (RAG)
- FastEmbed and ONNX Runtime for local CPU inference
- BGE Small English v1.5 embeddings and MiniLM cross-encoder reranking
- pgvector cosine similarity, PostgreSQL full-text search and BM25
- Reciprocal rank fusion, followed by reranking
- Background ingestion for plain text, Markdown and PDFs, with pypdf for PDF extraction
- Server-Sent Events for streamed answers with source citations

### Agents and automation
- LangGraph and checkpointed workflows
- FastMCP and Model Context Protocol (MCP) over Streamable HTTP
- Typed tool calling
- Versioned refund policies with automatic drafts below or at the limit and human review above it
- Separate requesters and reviewers, with approve, edit-and-approve and reject decisions
- Idempotency and append-only audit records

### Guardrails and evaluations
- Response-quality guardrails and evidence validation
- Duplicate-claim and answer-length limits
- Insufficient-evidence refusal
- Microsoft Presidio and spaCy for PII detection and redaction
- Versioned evaluation harness with 82 functional cases, including 12 answer-quality guardrail checks
- Deterministic checks and an optional hosted grounding judge
- Pilot quality and latency scorecards

### Model gateway and observability
- LiteLLM with configurable OpenRouter, OpenAI, Anthropic and Gemini routes
- Model routing, fallback and retries
- Redis-backed caching
- Per-workspace budgets and cost estimates
- OpenTelemetry and Langfuse
- Traces, p95 latency and time to first token

### Backend and data
- Python 3.12, asyncio and Uvicorn
- FastAPI, Pydantic v2 and OpenAPI
- SQLAlchemy 2, asyncpg, PostgreSQL and Redis
- Alembic migrations

### Identity and access
- Self-service workspaces, one-time invitations and role- and group-based access
- Workspace and document access filters applied in SQL before retrieval ranking
- Argon2 password hashing, JWT-backed sessions and HttpOnly cookies
- Optional OpenID Connect SSO via Authlib
- A scoped PostgreSQL read-only role for business tool queries

### Frontend
- React 19 and TypeScript
- Vite and Tailwind CSS
- Three.js, React Three Fiber and GLSL
- Wave Field animation with a reduced-motion fallback
- Workspace, approval, evaluation and trace views

### Business integrations
- Shopify GraphQL Admin API with app client credentials or an Admin API token
- Sandbox order imports and idempotent test refunds
- Order, ticket and refund tools
- Company onboarding and workspace management

### Testing and delivery
- pytest, pytest-asyncio, Vitest, Testing Library and Playwright
- uv, Ruff, npm and lockfiles
- GitHub Actions
- Docker Compose and Nginx locally
- Render, Neon PostgreSQL and Upstash Redis for the public demo
- Git and GitHub

### Planned extensions
- Temporal
- Qdrant
- Terraform infrastructure modules
- vLLM and GuideLLM

## Architecture

```mermaid
flowchart TD
    U[Workspace user] --> R[React frontend]
    R --> F[FastAPI backend]
    F --> K[Knowledge retrieval]
    F --> T[Business tools]
    F --> A[Approval workflow]
    F --> S[Shopify integration]
    K --> P[(PostgreSQL + pgvector)]
    T --> P
    A --> L[LangGraph]
    L --> P
    K --> G[LiteLLM gateway]
    G --> M[Model providers]
    F --> C[(Redis)]
    F --> O[OpenTelemetry]
```

## Getting started

Install Docker Desktop with Docker Compose and Python 3.12 or newer. Node.js 22 is needed for standalone frontend development.

```bash
git clone https://github.com/web-designer-coder/lex-gaurd.git
cd lex-gaurd
python scripts/bootstrap.py
docker compose up -d --build --wait
```

Open [http://localhost:5173](http://localhost:5173). Select **Login → Create a workspace** to register a company. The first account becomes its administrator.

### Optional demo data

```bash
docker compose run --rm seed
docker compose run --rm knowledge-seed
docker compose run --rm business-seed
```

Development account details are generated in `.local/credentials.json`. Acme and Northstar are optional demo workspaces.

## Core workflows

### Knowledge

Open **Knowledge**, index a document, wait for its job to complete and ask a question. Expand the source citation to review the evidence.

### Refund approvals

Open **Tools** to look up an order and submit a refund draft. Requests above the active policy limit go to **Approvals** for a separate reviewer. Administrators can publish new versions in **Refund policy**.

### Shopify sandbox

- Set `SHOPIFY_SHOP_DOMAIN`, `SHOPIFY_API_VERSION` and `SHOPIFY_TENANT_SLUG` for a development store and an existing LexGuard workspace.
- Set `SHOPIFY_CLIENT_ID` and `SHOPIFY_CLIENT_SECRET`, or use `SHOPIFY_ADMIN_ACCESS_TOKEN`. The installed app needs order permissions. See [the sample environment](.env.example).
- In **Shopify**, check the connection, import a test order and propose a refund. After any required approval, a reviewer can send the test refund and verify its result in Shopify.

### API and MCP

- FastAPI's OpenAPI documentation is available at [`/docs`](https://lexguard-t902.onrender.com/docs).
- The MCP endpoint is `/mcp/`. It uses workspace authentication and the same tool policies as the web console.
- The tool catalog includes `get_order`, `search_tickets`, `get_refund_policy`, `get_approval_status`, `draft_refund` and `update_ticket`.

### Model routing

Local extractive answers are the default. For hosted OpenRouter answers, configure the following values in the local `.env` file and restart the API.

```dotenv
ANSWER_MODE=gateway
OPENROUTER_API_KEY=your_api_key
MODEL_ROUTES=["openrouter/openrouter/free"]
```

```bash
docker compose up -d --force-recreate api
```

## Deployment

- [`render.yaml`](render.yaml) defines the Render Docker service. [`deploy/render/Dockerfile`](deploy/render/Dockerfile) builds the React frontend and packages it with FastAPI for same-origin requests.
- Render uses a direct Neon PostgreSQL connection with pgvector and an Upstash Redis TLS connection. Keep `DATABASE_URL`, `REDIS_URL` and `JWT_SECRET` in the hosting environment.
- For Neon certificate verification, set `PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt` when using the packaged image with a `verify-full` connection.
- The service runs Alembic migrations before startup, caches the retrieval models during the image build and uses smaller inference batches on the free instance.
- `/health/live` checks the API process. `/health/ready` also checks migrated PostgreSQL and Redis.
- Shopify, hosted model routing, SSO and external telemetry are configured separately. See [`.env.example`](.env.example) for setting names.

## Testing

The functional evaluation harness includes 82 cases, with 12 checks for answer quality
guardrails. The admin **Evaluations** section runs the same suite used by CI.
The pilot scorecard additionally measures live answer quality and latency.

Set `QUALITY_MAX_CLAIMS` (1–3) and `QUALITY_MAX_CHARACTERS` (100–900) in the
backend environment to adjust answer limits.

```bash
uv sync --frozen
uv run ruff check .
uv run pytest -q
uv run python -m app.evals.run
```

```bash
cd frontend
npm ci
npm test
npm run build
```

- Set `TEST_POSTGRES_URL` to a migrated test database to run PostgreSQL integration tests.
- The Playwright suite targets the isolated QA stack at `http://localhost:15173` via [`compose.qa.yml`](compose.qa.yml). It covers onboarding, document indexing, approvals, navigation and other browser workflows.
- [GitHub Actions](https://github.com/web-designer-coder/lex-gaurd/actions) runs lint, backend tests, retrieval and functional evaluations, a pilot scorecard, frontend tests and the production frontend build.

With the local application running, the pilot scorecard measures answer quality and latency.

```bash
python -m app.pilot.scorecard
python -m app.pilot.scorecard --concurrency 4 --repeats 3
```

## Retrieval benchmark

- [Benchmark questions and corpus additions](evals/retrieval_ablation_v1.json) cover 16 answerable questions and four unsupported questions across 18 synthetic documents.
- A cited answer counts as correct when its expected fact appears in a claim citing the labeled document. A correct refusal returns insufficient evidence for an unsupported question.
- All four variants use the same extractive answer code. Only the production reranked variant applies the cross-encoder score cutoff. The refusal comparison therefore measures the combined reranking and cutoff behavior.
- Timings cover retrieval and answer construction after warm-up. The local run used an AMD Ryzen 5 4600H with Docker under WSL2 and two inference threads, with 80 timing samples per variant. Timings exclude HTTP, browser work and cold starts.

| Retrieval variant | Correct cited answers | Correct refusals | Expected document in top 3 | Median | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keyword only | 15/16 | 0/4 | 16/16 | 4.18 ms | 9.30 ms |
| Vector only | 16/16 | 0/4 | 15/16 | 18.12 ms | 52.34 ms |
| Hybrid | 15/16 | 0/4 | 16/16 | 21.00 ms | 65.12 ms |
| Hybrid + reranker | 16/16 | 2/4 | 16/16 | 212.15 ms | 526.06 ms |

- Reranking produced one more correct cited answer than hybrid alone and correctly refused two more unsupported questions. The p95 cost rose by about 461 ms. Two unsupported questions still received answers.
- On answerable questions, 16 of 18 citations from the reranked variant pointed to the labeled source, compared with 15 of 22 for hybrid alone.
- Vector-only retrieval matched the reranked variant on correct cited answers in this small corpus. Its faster p95 and weaker refusal result make it a useful baseline for a larger customer-specific evaluation.

Start with a fresh Compose project after running the local bootstrap. The benchmark populates its own synthetic tenants and requires an empty, migrated local database. Pick an unused loopback port if 15458 is already in use.

```bash
DB_HOST_PORT=15458 docker compose -p lexguard-retrieval-bench up -d db
DB_HOST_PORT=15458 docker compose -p lexguard-retrieval-bench run --rm migrate
DB_HOST_PORT=15458 docker compose -p lexguard-retrieval-bench run --rm \
  -e ANSWER_MODE=extractive -e APP_ENV=development \
  migrate python -m app.knowledge.ablation --repeats 4
```

## Project structure

```text
app/                 FastAPI application and workflows
  knowledge/         Document processing and retrieval
  tools/             Business tools and approvals
  shopify/           Shopify integration
  evals/             Functional evaluations
  pilot/             Pilot scorecards
frontend/            React application and browser tests
migrations/          Alembic database migrations
evals/               Versioned evaluation cases
scripts/             Local operational commands
deploy/render/       Render image, model cache and frontend serving
tests/               Backend tests
.github/workflows/   GitHub Actions
```

## Services

| Service | Address |
| --- | --- |
| Web application | [Local frontend](http://localhost:5173) |
| API documentation | [Local OpenAPI](http://localhost:8000/docs) |
| Readiness | [Local readiness](http://localhost:8000/health/ready) |

## Project status

- Verified on the public demo with synthetic data: organization setup, invitations, document permissions, PDF and text ingestion, cited Q&A, policy publishing, business tools and the approval workflow.
- Verified against Shopify: a development-store order import, separately approved test refund and idempotent receipt replay.
- Verified in CI: all 82 functional evaluations. Hosted model judging, SSO and sustained traffic on the free instance are outside this verification.
