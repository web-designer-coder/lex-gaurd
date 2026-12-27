from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db import Tenant, User
from app.refund_policies import refund_rule_at
from app.shopify.client import ShopifyFault, paise, refund_payload, refund_status
from app.shopify.models import ShopifyOrder, ShopifyRefund
from app.tools.approval_models import ApprovalTask
from app.tools.models import AuditLog, Order, RefundDraft
from app.tools.service import READERS, digest


async def scoped_connection(db, settings, user):
    tenant = await db.get(Tenant, user.tenant_id)
    if not READERS.intersection(user.roles):
        raise ShopifyFault("shopify_permission_required", 403)
    if not settings.shopify_shop_domain or tenant.slug != settings.shopify_tenant_slug:
        raise ShopifyFault("shopify_not_configured", 404)


def audit(settings, user, operation, outcome, args, *, policy_version=None):
    return AuditLog(
        request_id=uuid4(), tenant_id=user.tenant_id, actor_id=user.id,
        tool_name=operation, outcome=outcome[:32],
        args_hash=digest(settings.jwt_secret, args), latency_ms=0, policy_version=policy_version,
    )


async def import_order(database, settings, user, client, numeric_id):
    external_id = f"gid://shopify/Order/{numeric_id}"
    async with database.sessions() as db:
        await scoped_connection(db, settings, user)
    shop = await client.check_store()
    remote = await client.order(external_id)
    if remote["id"] != external_id:
        raise ShopifyFault("shopify_order_mismatch", 502)
    reference = f"shopify_{numeric_id}"
    async with database.sessions.begin() as db:
        await db.execute(insert(Order).values(
            id=uuid4(), tenant_id=user.tenant_id, reference=reference,
            total_paise=paise(remote["totalPriceSet"]["shopMoney"]),
            status=remote["displayFinancialStatus"].lower(),
        ).on_conflict_do_nothing(index_elements=[Order.tenant_id, Order.reference]))
        local = await db.scalar(select(Order).where(
            Order.tenant_id == user.tenant_id, Order.reference == reference,
        ).with_for_update())
        mapping = await db.get(ShopifyOrder, local.id)
        if mapping and (mapping.shop_domain != client.domain or mapping.shop_id != shop["shop_id"]):
            raise ShopifyFault("shopify_order_mismatch")
        if not mapping:
            db.add(ShopifyOrder(order_id=local.id, tenant_id=user.tenant_id,
                               shop_domain=client.domain, shop_id=shop["shop_id"], external_id=external_id))
        local.total_paise = paise(remote["totalPriceSet"]["shopMoney"])
        local.status = remote["displayFinancialStatus"].lower()
        db.add(audit(settings, user, "shopify_order_import", "succeeded", {"reference": reference}))
        return {"reference": reference, "total_paise": local.total_paise, "currency": "INR",
                "status": local.status, "test_order": True}


async def authorized_draft(db, settings, user, draft_id):
    await scoped_connection(db, settings, user)
    if not {"admin", "billing_lead"}.intersection(user.roles):
        raise ShopifyFault("shopify_reviewer_required", 403)
    draft = await db.scalar(select(RefundDraft).where(
        RefundDraft.id == draft_id, RefundDraft.tenant_id == user.tenant_id,
    ))
    if not draft:
        raise ShopifyFault("shopify_draft_not_found", 404)
    requester = await db.get(User, draft.actor_id)
    if not requester or requester.tenant_id != user.tenant_id or not requester.active or not READERS.intersection(requester.roles):
        raise ShopifyFault("shopify_requester_access_revoked")
    rule = await refund_rule_at(db, draft.tenant_id, draft.policy_version)
    if rule is None:
        raise ShopifyFault("shopify_refund_policy_missing")
    if draft.approval_required or rule.requires_review(draft.amount_paise):
        approval = await db.scalar(select(ApprovalTask).where(
            ApprovalTask.tenant_id == user.tenant_id, ApprovalTask.status == "approved",
            ApprovalTask.requester_id == draft.actor_id, ApprovalTask.policy_version == draft.policy_version,
            ApprovalTask.reviewer_id != ApprovalTask.requester_id,
            ApprovalTask.result["draft_id"].astext == str(draft.id),
        ))
        if not approval:
            raise ShopifyFault("shopify_approval_required")
    order = await db.scalar(select(Order).where(
        Order.tenant_id == user.tenant_id, Order.reference == draft.order_reference,
    ).with_for_update())
    mapping = await db.get(ShopifyOrder, order.id) if order else None
    if not mapping or mapping.tenant_id != user.tenant_id or mapping.shop_domain != settings.shopify_shop_domain:
        raise ShopifyFault("shopify_import_required")
    return draft, order, mapping


def receipt(row, policy_version):
    return {"draft_id": str(row.draft_id), "status": row.status,
            "external_refund_id": row.external_refund_id, "error_code": row.error_code,
            "policy_version": policy_version}


async def execute_refund(database, settings, user, client, draft_id, refresh=False):
    # Commit the exact intent before contacting Shopify. Keep the key and input
    # unchanged across retries, including a timeout or a process restart.
    async with database.sessions.begin() as db:
        draft, order, mapping = await authorized_draft(db, settings, user, draft_id)
        row = await db.get(ShopifyRefund, draft_id)
        if row is None:
            if refresh:
                raise ShopifyFault("shopify_execution_not_found", 404)
            other = await db.scalar(select(ShopifyRefund.draft_id).where(
                ShopifyRefund.order_id == order.id,
                ShopifyRefund.status.in_(["prepared", "unknown", "pending"]),
            ).limit(1))
            if other:
                raise ShopifyFault("shopify_other_refund_unsettled")
            shop = await client.check_store()
            if shop["shop_id"] != mapping.shop_id:
                raise ShopifyFault("shopify_order_mismatch")
            remote = await client.order(mapping.external_id)
            payload = refund_payload(remote, draft.amount_paise, draft.id)
            db.add(ShopifyRefund(
                draft_id=draft.id, tenant_id=user.tenant_id, order_id=order.id,
                shop_domain=client.domain, shop_id=mapping.shop_id, api_version=client.version,
                payload=payload, status="prepared",
            ))
            db.add(audit(settings, user, "shopify_refund_prepare", "prepared", {"draft_id": str(draft.id)},
                         policy_version=draft.policy_version))

    async with database.sessions.begin() as db:
        draft, _, mapping = await authorized_draft(db, settings, user, draft_id)
        row = await db.get(ShopifyRefund, draft_id, with_for_update=True)
        if row.shop_domain != client.domain or row.api_version != client.version or row.shop_id != mapping.shop_id:
            raise ShopifyFault("shopify_connection_changed")
        if row.status in {"succeeded", "failed", "rejected"}:
            db.add(audit(settings, user, "shopify_refund_execute", "replayed", {"draft_id": str(draft_id)},
                         policy_version=draft.policy_version))
            return receipt(row, draft.policy_version)
        try:
            row.error_code = None
            shop = await client.check_store()
            if shop["shop_id"] != row.shop_id:
                raise ShopifyFault("shopify_order_mismatch")
            if row.status == "pending" or refresh:
                remote = await client.find_refund(mapping.external_id, row.payload["note"], row.external_refund_id)
                if remote:
                    row.external_refund_id = remote["id"]
                    row.status = refund_status(remote)
            else:
                created = row.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                if datetime.now(UTC) - created >= timedelta(hours=24):
                    row.status = "unknown"
                    row.error_code = "shopify_retry_window_expired"
                else:
                    # Check that the order remains a test order, even on a retry.
                    await client.order(mapping.external_id)
                    remote = await client.create_refund(row.payload, str(row.draft_id))
                    row.external_refund_id = remote["id"]
                    row.status = refund_status(remote)
        except ShopifyFault as exc:
            row.status = "rejected" if exc.code == "shopify_refund_rejected" else "unknown"
            row.error_code = exc.code
        db.add(audit(settings, user, "shopify_refund_refresh" if refresh else "shopify_refund_execute",
                     row.status, {"draft_id": str(draft_id)}, policy_version=draft.policy_version))
        return receipt(row, draft.policy_version)
