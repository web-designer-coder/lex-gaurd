FROM node:22-alpine AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.8.22 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
COPY evals ./evals
COPY migrations ./migrations
COPY alembic.ini ./
ENV MODEL_CACHE_DIR=/models
COPY deploy/render/web.py ./render_web.py
COPY deploy/render/cache_models.py ./cache_models.py
COPY --from=frontend /web/dist ./static
RUN useradd --create-home appuser && mkdir /models && chown appuser:appuser /models
USER appuser
RUN python cache_models.py
ENV HF_HUB_OFFLINE=1 INFERENCE_LOW_MEMORY=true INFERENCE_THREADS=1 MALLOC_ARENA_MAX=2
CMD ["sh", "-ec", "export PUBLIC_ORIGINS=\"${RENDER_EXTERNAL_URL:?}\" MCP_ALLOWED_HOSTS=\"${RENDER_EXTERNAL_HOSTNAME:?}\"; alembic upgrade head; exec uvicorn render_web:create_web --factory --host 0.0.0.0 --port \"${PORT:-10000}\" --no-access-log"]
