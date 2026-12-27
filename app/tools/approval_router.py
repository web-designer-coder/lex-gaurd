from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from redis.exceptions import RedisError
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, get_db
from app.db import User
from app.tools.approval_models import ApprovalTask
from app.tools.approvals import REVIEWERS, decide
from app.tools.contracts import AmountPaise, Arguments, Key, Reference, RefundReason
from app.tools.service import ToolFault

router = APIRouter(prefix="/api/approvals", tags=["Refund approvals"])

Status = Literal["pending", "approved", "rejected"]


class Decision(Arguments):
    idempotency_key: Key


class EditedDecision(Decision):
    amount_paise: AmountPaise
    reason: RefundReason


class Proposal(BaseModel):
    order_reference: Reference
    amount_paise: AmountPaise
    reason: RefundReason


class ApprovalView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    requester_id: UUID
    requester_name: str | None = None
    reviewer_id: UUID | None
    policy_rule: str
    policy_version: int
    status: Status
    proposed_args: Proposal
    edited_args: Proposal | None
    result: dict | None
    created_at: datetime
    resolved_at: datetime | None


class Inbox(BaseModel):
    tasks: list[ApprovalView]
    can_review: bool
    has_more: bool


def scoped_tasks(user):
    query = (
        select(ApprovalTask, User.display_name)
        .outerjoin(User, and_(User.id == ApprovalTask.requester_id, User.tenant_id == ApprovalTask.tenant_id))
        .where(ApprovalTask.tenant_id == user.tenant_id)
    )
    if not REVIEWERS.intersection(user.roles):
        query = query.where(ApprovalTask.requester_id == user.id)
    return query


def task_view(row):
    task, name = row
    return ApprovalView.model_validate(task).model_copy(update={"requester_name": name})


@router.get("", response_model=Inbox)
async def inbox(
    status: Status = "pending",
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        scoped_tasks(user).where(ApprovalTask.status == status)
        .order_by(ApprovalTask.created_at.desc(), ApprovalTask.id.desc()).offset(offset).limit(21)
    )).all()
    return {"tasks": [task_view(row) for row in rows[:20]], "can_review": bool(REVIEWERS.intersection(user.roles)),
            "has_more": len(rows) > 20}


@router.get("/{task_id}", response_model=ApprovalView)
async def approval(task_id: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    row = (await db.execute(scoped_tasks(user).where(ApprovalTask.id == task_id))).one_or_none()
    if row is None:
        raise HTTPException(404, "not_found")
    return task_view(row)


async def resolve(task_id, action, body, request, user):
    # Rate limiting is per authenticated reviewer. PostgreSQL owns decision correctness.
    if REVIEWERS.intersection(user.roles):
        try:
            count = await request.app.state.redis.eval(
                "local n=redis.call('INCR',KEYS[1]); "
                "if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
                1, f"approval:review:{user.tenant_id}:{user.id}",
            )
        except RedisError as exc:
            raise HTTPException(503, "Approval service temporarily unavailable") from exc
        if count > 60:
            raise HTTPException(429, "Too many review attempts", headers={"Retry-After": "60"})
    try:
        result = await decide(
            request.app.state.db, request.app.state.settings.jwt_secret, user, task_id, action, body
        )
    except ToolFault as exc:
        raise HTTPException(exc.status, exc.code) from exc
    return {"result": result}


@router.post("/{task_id}/approve")
async def approve(task_id: UUID, body: Decision, request: Request, user: User = Depends(current_user)):
    return await resolve(task_id, "approve", body, request, user)


@router.post("/{task_id}/edit")
async def edit(task_id: UUID, body: EditedDecision, request: Request, user: User = Depends(current_user)):
    return await resolve(task_id, "edit", body, request, user)


@router.post("/{task_id}/reject")
async def reject(task_id: UUID, body: Decision, request: Request, user: User = Depends(current_user)):
    return await resolve(task_id, "reject", body, request, user)
