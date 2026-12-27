"""Tenant-scoped refund decisions. All effects commit with the graph checkpoint."""

import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select

from app.db import User
from app.tools.approval_models import ApprovalTask
from app.tools.contracts import DraftRefund
from app.tools.models import AuditLog
from app.tools.refund_graph import resume_refund
from app.tools.service import (
    READERS,
    ToolFault,
    create_refund_draft,
    digest,
    reserve_receipt,
    save_receipt,
)

REVIEWERS = frozenset({"billing_lead", "admin"})


async def decide(database, secret, reviewer, task_id: UUID, action, body):
    started = time.perf_counter()
    request_id = uuid4()
    args_hash = digest(secret, {
        "operation": "refund_review", "actor": str(reviewer.id), "task": str(task_id),
        "action": action, "arguments": body.model_dump(mode="json"),
    })
    visible_task = None
    policy_version = None

    def audit(outcome, state=None):
        return AuditLog(
            request_id=request_id, tenant_id=reviewer.tenant_id, actor_id=reviewer.id,
            tool_name=f"refund_review_{action}", args_hash=args_hash, outcome=outcome,
            approval_task_id=visible_task, approval_state=state,
            policy_version=policy_version,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    try:
        if not REVIEWERS.intersection(reviewer.roles):
            raise ToolFault("reviewer_required", 403)
        async with database.sessions.begin() as db:
            task = await db.scalar(
                select(ApprovalTask)
                .where(ApprovalTask.tenant_id == reviewer.tenant_id, ApprovalTask.id == task_id)
                .with_for_update()
            )
            if task is None:
                raise ToolFault("not_found", 404)
            visible_task = task.id
            policy_version = task.policy_version
            if task.requester_id == reviewer.id:
                raise ToolFault("self_approval_forbidden", 403)
            # Single-row serialization covers competing decisions even with different keys.
            existing = await reserve_receipt(db, task.tenant_id, body.idempotency_key, args_hash)
            if existing is not None:
                db.add(audit("replayed", existing["approval_state"]))
                return {**existing, "policy_version": task.policy_version}
            if task.status != "pending":
                raise ToolFault("approval_already_resolved", 409)
            status = "rejected" if action == "reject" else "approved"
            state, checkpoint = await resume_refund(task.id, task.checkpoint, status)
            if state.get("decision") != status or state.get("__interrupt__"):
                raise RuntimeError("Refund graph failed to resume its review gate")
            proposed = DraftRefund.model_validate({
                **task.proposed_args, "idempotency_key": task.idempotency_key,
            })
            effective = proposed
            if action == "edit":
                effective = DraftRefund(
                    order_reference=proposed.order_reference, idempotency_key=proposed.idempotency_key,
                    amount_paise=body.amount_paise, reason=body.reason,
                )
                task.edited_args = effective.model_dump(exclude={"idempotency_key"})
            if status == "approved":
                requester = await db.scalar(
                    select(User).where(
                        User.id == task.requester_id, User.tenant_id == task.tenant_id,
                        User.active.is_(True),
                    ).with_for_update(read=True)
                )
                if requester is None or not READERS.intersection(requester.roles):
                    raise ToolFault("requester_access_revoked", 409)
                result = await create_refund_draft(
                    db, requester, effective, policy_version=task.policy_version, approval_required=True,
                )
            else:
                result = {
                    "status": "rejected", "order_reference": proposed.order_reference,
                    "amount_paise": proposed.amount_paise,
                }
            result.update(approval_task_id=str(task.id), approval_state=status, policy_version=task.policy_version)
            task.checkpoint = checkpoint
            task.status = status
            task.reviewer_id = reviewer.id
            task.resolved_at = datetime.now(UTC)
            task.result = result
            await save_receipt(db, task.tenant_id, task.idempotency_key, result)
            await save_receipt(db, task.tenant_id, body.idempotency_key, result)
            db.add(audit("succeeded", status))
            return result
    except Exception as exc:
        outcome = exc.code if isinstance(exc, ToolFault) else "internal_error"
        async with database.sessions.begin() as db:
            db.add(audit(outcome))
        if isinstance(exc, ToolFault):
            raise
        raise ToolFault("internal_error", 500) from exc
