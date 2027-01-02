"""The only execution path for business tools. No caller-supplied SQL or tenant IDs."""

import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout

from app.refund_policies import BASELINE_VERSION, RefundRule, active_refund_rule
from app.tools.approval_access import visible_approvals
from app.tools.approval_models import ApprovalTask
from app.tools.contracts import (
    DraftRefund,
    GetApprovalStatus,
    GetOrder,
    GetRefundPolicy,
    SearchTickets,
    UpdateTicket,
)
from app.tools.models import AuditLog, Order, RefundDraft, RefundPolicy, Ticket, ToolReceipt
from app.tools.refund_graph import start_refund
from app.untrusted import safe_tool_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolSpec:
    schema: type
    roles: frozenset[str]
    writes: bool = False


READERS = frozenset({"support_agent", "billing_lead", "admin"})
TOOLS = {
    "get_order": ToolSpec(GetOrder, READERS),
    "search_tickets": ToolSpec(SearchTickets, READERS),
    "get_refund_policy": ToolSpec(GetRefundPolicy, READERS),
    "get_approval_status": ToolSpec(GetApprovalStatus, frozenset()),
    "draft_refund": ToolSpec(DraftRefund, READERS, True),
    "update_ticket": ToolSpec(UpdateTicket, READERS, True),
}


class ToolFault(Exception):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code = code
        self.status = status


def digest(secret: str, value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hmac.new(secret.encode(), data.encode(), hashlib.sha256).hexdigest()


def catalog(user):
    return [
        {"name": name, "writes": spec.writes, "schema": spec.schema.model_json_schema()}
        for name, spec in TOOLS.items()
        if name == "get_approval_status" or spec.roles.intersection(user.roles)
    ]


async def read_tool(db, tenant, name, args):
    # The local role has SELECT only on business tables. RLS also scopes the role.
    await db.execute(
        text("SELECT set_config('policyguard.tenant_id', :tenant, true)"), {"tenant": str(tenant)}
    )
    await db.execute(text("SET LOCAL ROLE readonly_agent"))
    if name == "get_order":
        row = (
            (
                await db.execute(
                    select(Order.reference, Order.total_paise, Order.status)
                    .where(Order.tenant_id == tenant, Order.reference == args.reference)
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise ToolFault("not_found", 404)
        result = dict(row)
    elif name == "search_tickets":
        # Escape wildcard characters so the query is a literal substring.
        query = args.query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = (
            (
                await db.execute(
                    select(Ticket.reference, Ticket.order_reference, Ticket.subject, Ticket.status)
                    .where(
                        Ticket.tenant_id == tenant, Ticket.subject.ilike(f"%{query}%", escape="\\")
                    )
                    .order_by(Ticket.reference)
                    .limit(args.limit)
                )
            )
            .mappings()
            .all()
        )
        result = {"tickets": [
            {**row, "subject": safe_tool_text(row["subject"])} for row in rows
        ]}
    else:
        row = (
            (
                await db.execute(
                    select(RefundPolicy.summary, RefundPolicy.currency)
                    .where(RefundPolicy.tenant_id == tenant)
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
        result = {"currency": "INR", "summary": safe_tool_text(row["summary"]) if row
                  else "Refund drafts do not issue payments."}
    await db.execute(text("RESET ROLE"))
    if name == "get_refund_policy":
        rule = await active_refund_rule(db, tenant)
        result.update(policy_version=rule.version, automatic_limit_paise=rule.automatic_limit_paise,
                      review_mode="all" if rule.automatic_limit_paise == 0 else "above_limit")
    return result


async def read_approval_status(db, user, args):
    task = await db.scalar(visible_approvals(
        select(ApprovalTask).where(ApprovalTask.id == UUID(args.task_id)).limit(1), user,
    ))
    if task is None:
        raise ToolFault("not_found", 404)
    return {
        "approval_task_id": str(task.id), "status": task.status,
        "policy_version": task.policy_version,
        "proposed_args": task.proposed_args, "edited_args": task.edited_args,
        "draft_id": (task.result or {}).get("draft_id"),
    }


async def validate_refund(db, tenant_id, args):
    order = await db.scalar(
        select(Order)
        .where(Order.tenant_id == tenant_id, Order.reference == args.order_reference)
        .with_for_update()
    )
    if not order:
        raise ToolFault("not_found", 404)
    if args.amount_paise > order.total_paise:
        raise ToolFault("amount_exceeds_order", 422)


async def create_refund_draft(db, user, args, *, policy_version, approval_required):
    await validate_refund(db, user.tenant_id, args)
    draft = RefundDraft(
        tenant_id=user.tenant_id, actor_id=user.id, order_reference=args.order_reference,
        amount_paise=args.amount_paise, reason=args.reason, policy_version=policy_version,
        approval_required=approval_required,
    )
    db.add(draft)
    await db.flush()
    return {
        "draft_id": str(draft.id), "order_reference": draft.order_reference,
        "amount_paise": draft.amount_paise, "status": "draft", "policy_version": draft.policy_version,
    }


async def write_tool(db, user, name, args, request_id, policy: RefundRule | None = None):
    if name == "draft_refund":
        if policy is None:
            raise RuntimeError("Refund draft requires a policy version")
        task_id = uuid4()
        state, checkpoint = await start_refund(task_id, args.amount_paise, policy)
        if state.get("decision") == "automatic":
            return await create_refund_draft(db, user, args, policy_version=policy.version, approval_required=False)
        if not state.get("__interrupt__"):
            raise RuntimeError("Refund graph failed to reach its review gate")
        await validate_refund(db, user.tenant_id, args)
        db.add(ApprovalTask(
            id=task_id, tenant_id=user.tenant_id, requester_id=user.id, request_id=request_id,
            idempotency_key=args.idempotency_key, policy_rule=policy.rule_id, policy_version=policy.version,
            proposed_args=args.model_dump(exclude={"idempotency_key"}), checkpoint=checkpoint,
        ))
        return {
            "status": "pending_approval", "approval_task_id": str(task_id),
            "order_reference": args.order_reference, "amount_paise": args.amount_paise,
            "policy_version": policy.version,
        }
    ticket = await db.scalar(
        select(Ticket)
        .where(Ticket.tenant_id == user.tenant_id, Ticket.reference == args.reference)
        .with_for_update()
        .limit(1)
    )
    if not ticket:
        raise ToolFault("not_found", 404)
    ticket.status = args.status
    return {"reference": ticket.reference, "status": ticket.status}


async def reserve_receipt(db, tenant_id, key, args_hash):
    inserted = await db.scalar(
        insert(ToolReceipt)
        .values(tenant_id=tenant_id, idempotency_key=key, args_hash=args_hash, result=None)
        .on_conflict_do_nothing()
        .returning(ToolReceipt.idempotency_key)
    )
    if inserted is not None:
        return None
    receipt = await db.get(ToolReceipt, (tenant_id, key))
    if receipt.args_hash != args_hash or receipt.result is None:
        raise ToolFault("idempotency_conflict", 409)
    return receipt.result


async def save_receipt(db, tenant_id, key, result):
    await db.execute(
        update(ToolReceipt)
        .where(ToolReceipt.tenant_id == tenant_id, ToolReceipt.idempotency_key == key)
        .values(result=result)
    )


async def execute(database, secret: str, user, name: str, raw: dict):
    started = time.perf_counter()
    request_id = uuid4()
    spec = TOOLS.get(name)
    safe_name = name if spec else "unknown"
    args_hash = digest(secret, {"actor": str(user.id), "tool": safe_name, "arguments": raw})
    policy_version = None

    def audit(outcome, result=None):
        task_id = result.get("approval_task_id") if result else None
        approval_state = None
        if task_id:
            approval_state = result["status"] if name == "get_approval_status" else result.get("approval_state", "pending")
        return AuditLog(
            request_id=request_id,
            tenant_id=user.tenant_id,
            actor_id=user.id,
            tool_name=safe_name,
            args_hash=args_hash,
            outcome=outcome,
            approval_task_id=UUID(task_id) if task_id else None,
            approval_state=approval_state,
            policy_version=result.get("policy_version", policy_version) if result else policy_version,
            latency_ms=max(0, int((time.perf_counter() - started) * 1000)),
        )

    try:
        if not spec:
            raise ToolFault("unknown_tool", 404)
        if name != "get_approval_status" and not spec.roles.intersection(user.roles):
            raise ToolFault("forbidden", 403)
        try:
            args = spec.schema.model_validate(raw)
        except ValidationError as exc:
            raise ToolFault("invalid_arguments", 422) from exc
        async with database.sessions.begin() as db:
            if spec.writes:
                # A concurrent insert waits for the first transaction. Its committed result is replayed.
                result = await reserve_receipt(db, user.tenant_id, args.idempotency_key, args_hash)
                if result is not None:
                    outcome = "replayed"
                    if name == "draft_refund" and "policy_version" not in result:
                        result = {**result, "policy_version": BASELINE_VERSION}
                else:
                    policy = await active_refund_rule(db, user.tenant_id) if name == "draft_refund" else None
                    if policy:
                        policy_version = policy.version
                    result = await write_tool(db, user, name, args, request_id, policy)
                    await save_receipt(db, user.tenant_id, args.idempotency_key, result)
                    outcome = "pending_approval" if result["status"] == "pending_approval" else "succeeded"
            else:
                result = (await read_approval_status(db, user, args) if name == "get_approval_status"
                          else await read_tool(db, user.tenant_id, name, args))
                outcome = "succeeded"
            db.add(audit(outcome, result))
        return result
    except Exception as exc:
        if isinstance(exc, ToolFault):
            fault = exc
        elif isinstance(exc, (OperationalError, InterfaceError, DatabaseTimeout, OSError)) or (
            isinstance(exc, DBAPIError) and exc.connection_invalidated
        ):
            fault = ToolFault("service_unavailable", 503)
        else:
            fault = ToolFault("internal_error", 500)
        # Failed business transactions roll back before their audit is appended.
        try:
            async with database.sessions.begin() as db:
                db.add(audit(fault.code))
        except (SQLAlchemyError, OSError):
            logger.warning("Could not record tool failure request_id=%s outcome=%s", request_id, fault.code)
        raise fault from None
