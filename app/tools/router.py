from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, get_db
from app.db import User
from app.tools.contracts import InvokeRequest
from app.tools.models import AuditLog
from app.tools.service import ToolFault, catalog, execute
from app.trace_store import capture_trace

router = APIRouter(prefix="/api/tools", tags=["Scoped tools"])


@router.get("/catalog")
async def tool_catalog(user: User = Depends(current_user)):
    return {"tools": catalog(user)}


@router.post("/invoke")
async def invoke_tool(body: InvokeRequest, request: Request, user: User = Depends(current_user)):
    try:
        async with capture_trace(request.app.state.telemetry, request.app.state.redis,
                                 user.tenant_id, "tools.invoke"):
            result = await execute(
                request.app.state.db,
                request.app.state.settings.jwt_secret,
                user,
                body.name,
                body.arguments,
            )
    except ToolFault as exc:
        raise HTTPException(exc.status, exc.code) from exc
    return {"result": result}


@router.get("/audit")
async def audit_records(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if "admin" not in user.roles:
        raise HTTPException(403, "Administrator access required")
    rows = (
        (
            await db.execute(
                select(
                    AuditLog.id,
                    AuditLog.request_id,
                    AuditLog.tool_name,
                    AuditLog.outcome,
                    AuditLog.approval_task_id,
                    AuditLog.approval_state,
                    AuditLog.policy_version,
                    AuditLog.latency_ms,
                    AuditLog.created_at,
                )
                .where(AuditLog.tenant_id == user.tenant_id)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                .limit(50)
            )
        )
        .mappings()
        .all()
    )
    return {"records": [dict(row) for row in rows]}
