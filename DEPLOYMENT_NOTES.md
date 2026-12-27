# Deployment and VPC planning notes

For pilot measurement, scheduled checks and snapshot verification, see
[PILOT_OPERATIONS.md](PILOT_OPERATIONS.md).

## Current deployment

Docker Compose runs the web proxy, FastAPI service, PostgreSQL with pgvector, and Redis. The migration service runs before the API. Local model files persist in the `modelcache` volume. PostgreSQL data persists in `pgdata`.

## Proposed managed deployment

For a cloud deployment, plan a VPC around the application services and their data dependencies. The public web entry point serves the React application and forwards API requests to the FastAPI service. PostgreSQL with pgvector and Redis provide persistence and caching. Place these services according to the cloud provider's supported managed-service topology.

Estimate API replicas from measured request latency, inference CPU and concurrent queries. Size PostgreSQL from corpus size, vector dimensions and query load. Size Redis from expected cache and trace volumes. Hosted model traffic and telemetry exports are optional external dependencies.

Terraform VPC modules and self-hosted vLLM/GuideLLM remain deferred. This repository does not provision a cloud deployment. Cloud cost, availability targets and deployment-specific controls require an environment design.

## Local lifecycle

Run `docker compose up --build -d` to build and start the stack. Check `docker compose ps` and `/health/ready` through the web proxy. Use `docker compose down` to stop services while retaining named volumes. See [README.md](README.md) for bootstrap and seed commands.
