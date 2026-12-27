"""Workspace views for functional evaluations and recent operation traces."""

import asyncio
import json
from datetime import UTC, datetime
from time import perf_counter

from fastapi import APIRouter, Depends, HTTPException, Request
from redis.exceptions import RedisError

from app.auth import current_user
from app.db import User
from app.trace_store import recent_traces

router = APIRouter(prefix="/api/operations", tags=["Workspace operations"])
_evaluation_lock = asyncio.Lock()


async def workspace_admin(user: User = Depends(current_user)) -> User:
    if "admin" not in user.roles:
        raise HTTPException(403, "Administrator access required")
    return user


def report_key(tenant_id):
    return f"lexguard:functional-eval:{tenant_id}"


@router.get("/traces")
async def traces(request: Request, user: User = Depends(workspace_admin)):
    try:
        return {"traces": await recent_traces(request.app.state.redis, user.tenant_id)}
    except RedisError as exc:
        raise HTTPException(503, "Trace storage is unavailable") from exc


@router.get("/evaluations")
async def latest_evaluation(request: Request, user: User = Depends(workspace_admin)):
    try:
        raw = await request.app.state.redis.get(report_key(user.tenant_id))
    except RedisError as exc:
        raise HTTPException(503, "Evaluation storage is unavailable") from exc
    return {"report": json.loads(raw) if raw else None}


@router.post("/evaluations")
async def run_evaluation(request: Request, user: User = Depends(workspace_admin)):
    from app.evals.run import DEFAULT_SUITE, evaluate, load_suite

    async with _evaluation_lock:
        started = perf_counter()
        report = await evaluate(load_suite(DEFAULT_SUITE))
        report["created_at"] = datetime.now(UTC).isoformat()
        report["duration_ms"] = round((perf_counter() - started) * 1000, 2)
        try:
            await request.app.state.redis.set(report_key(user.tenant_id), json.dumps(report), ex=604800)
        except RedisError as exc:
            raise HTTPException(503, "Evaluation storage is unavailable") from exc
    return {"report": report}
