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

## Technology and engineering stack

### AI and RAG
- Retrieval-Augmented Generation (RAG)
- FastEmbed and text embeddings
- Hybrid semantic and keyword retrieval
- PostgreSQL full-text search and pgvector
- Reranking, source citations and extractive answers

### Agents and automation
- LangGraph and checkpointed workflows
- FastMCP and Model Context Protocol (MCP)
- Typed tool calling
- Human-in-the-loop approvals
- Idempotency and audit records

### Guardrails and evaluations
- Response-quality guardrails and evidence validation
- Duplicate-claim and answer-length limits
- Insufficient-evidence refusal
- Microsoft Presidio for PII processing
- Versioned evaluation harness with 82 functional cases
- Deterministic graders and model-based judging
- Pilot quality and latency scorecards

### Model gateway and observability
- LiteLLM and OpenRouter
- Model routing, fallback and retries
- Redis-backed caching
- Per-workspace budgets and cost estimates
- OpenTelemetry and Langfuse
- Traces, p95 latency and time to first token

### Backend and data
- Python 3.12, asyncio and Uvicorn
- FastAPI and Pydantic
- REST APIs and SQL
- PostgreSQL, pgvector and Redis
- Alembic migrations

### Frontend
- React and TypeScript
- Vite and Tailwind CSS
- Three.js, React Three Fiber and GLSL
- Wave Field animation
- Workspace, approval, evaluation and trace views

### Business integrations
- Shopify Admin API
- Sandbox order imports and test refunds
- Order, ticket and refund tools
- Company onboarding and workspace management

### Testing and delivery
- pytest, Vitest and Playwright
- GitHub Actions
- Docker and Docker Compose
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

Configure a Shopify development store in the backend environment. Open **Shopify**, check the connection, import a test order and propose a refund. After any required approval, a reviewer can confirm the test refund and verify its result in Shopify.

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

## Testing

The functional evaluation harness includes 82 cases, with 12 checks for answer quality
guardrails. The admin **Evaluations** section runs the same suite used by CI.
The pilot scorecard additionally measures live answer quality and latency.

Set `QUALITY_MAX_CLAIMS` (1–3) and `QUALITY_MAX_CHARACTERS` (100–900) in the
backend environment to adjust answer limits.

```bash
python -m pytest -q
python -m app.evals.run
```

```bash
cd frontend
npm ci
npm test
npm run build
```

With the local application running, the pilot scorecard measures answer quality and latency.

```bash
python -m app.pilot.scorecard
python -m app.pilot.scorecard --concurrency 4 --repeats 3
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
tests/               Backend tests
.github/workflows/   GitHub Actions
```

## Services

| Service | Address |
| --- | --- |
| Web application | http://localhost:5173 |
| API documentation | http://localhost:8000/docs |
| Readiness | http://localhost:8000/health/ready |

## Project status

The local application supports company onboarding, knowledge retrieval, business tools, refund approvals and Shopify test workflows. External model providers and Shopify require their own configuration.
