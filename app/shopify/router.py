from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.auth import current_user, get_db
from app.db import User
from app.shopify.client import ShopifyClient, ShopifyFault
from app.shopify.models import ShopifyOrder, ShopifyRefund
from app.shopify.service import audit, execute_refund, import_order, scoped_connection
from app.tools.models import Order, RefundDraft
from app.trace_store import capture_trace

router = APIRouter(prefix="/api/integrations/shopify", tags=["Shopify sandbox"])


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]


async def action(request, user, operation, callback):
    settings = request.app.state.settings
    start = perf_counter()
    try:
        async with capture_trace(request.app.state.telemetry, request.app.state.redis,
                                 user.tenant_id, f"shopify.{operation}"):
            client = getattr(request.app.state, "shopify_client", None) or ShopifyClient(settings)
            return await callback(client)
    except ShopifyFault as exc:
        async with request.app.state.db.sessions.begin() as db:
            record = audit(settings, user, f"shopify_{operation}", exc.code, {})
            record.latency_ms = int((perf_counter() - start) * 1000)
            db.add(record)
        raise HTTPException(exc.status, exc.code) from None


@router.get("/status")
async def status(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    settings = request.app.state.settings
    try:
        await scoped_connection(db, settings, user)
    except ShopifyFault as exc:
        if exc.code == "shopify_not_configured":
            return {"configured": False}
        raise HTTPException(exc.status, exc.code) from None
    return {"configured": True, "domain": settings.shopify_shop_domain,
            "api_version": settings.shopify_api_version, "currency": "INR",
            "can_execute": bool({"admin", "billing_lead"}.intersection(user.roles))}


@router.post("/check")
async def check(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    async def run(client):
        await scoped_connection(db, request.app.state.settings, user)
        return await client.check_store()
    return await action(request, user, "check", run)


@router.post("/orders/import")
async def sync(body: ImportRequest, request: Request, user: User = Depends(current_user)):
    return await action(request, user, "order_import", lambda client: import_order(
        request.app.state.db, request.app.state.settings, user, client, body.order_id,
    ))


@router.get("/orders")
async def orders(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    try:
        await scoped_connection(db, request.app.state.settings, user)
    except ShopifyFault as exc:
        raise HTTPException(exc.status, exc.code) from None
    rows = (await db.execute(select(Order.reference, Order.total_paise, Order.status)
                            .join(ShopifyOrder, ShopifyOrder.order_id == Order.id)
                            .where(Order.tenant_id == user.tenant_id, ShopifyOrder.tenant_id == user.tenant_id,
                                   ShopifyOrder.shop_domain == request.app.state.settings.shopify_shop_domain)
                            .order_by(Order.reference).limit(50))).mappings().all()
    return {"orders": [dict(row) for row in rows]}


@router.get("/refunds")
async def refunds(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    try:
        await scoped_connection(db, request.app.state.settings, user)
    except ShopifyFault as exc:
        raise HTTPException(exc.status, exc.code) from None
    scope = [RefundDraft.tenant_id == user.tenant_id, ShopifyOrder.tenant_id == user.tenant_id,
             ShopifyOrder.shop_domain == request.app.state.settings.shopify_shop_domain]
    if not {"admin", "billing_lead"}.intersection(user.roles):
        scope.append(RefundDraft.actor_id == user.id)
    rows = (await db.execute(select(
        RefundDraft.id, RefundDraft.order_reference, RefundDraft.amount_paise, RefundDraft.policy_version,
        ShopifyRefund.status, ShopifyRefund.external_refund_id,
    ).join(Order, (Order.tenant_id == RefundDraft.tenant_id) & (Order.reference == RefundDraft.order_reference))
      .join(ShopifyOrder, ShopifyOrder.order_id == Order.id)
      .outerjoin(ShopifyRefund, ShopifyRefund.draft_id == RefundDraft.id)
      .where(*scope).order_by(RefundDraft.created_at.desc(), RefundDraft.id).limit(50))).mappings().all()
    return {"refunds": [{**row, "id": str(row["id"]), "status": row["status"] or "ready"} for row in rows]}


@router.post("/refunds/{draft_id}/execute")
async def execute(draft_id: UUID, request: Request, user: User = Depends(current_user)):
    return await action(request, user, "refund_execute", lambda client: execute_refund(
        request.app.state.db, request.app.state.settings, user, client, draft_id,
    ))


@router.post("/refunds/{draft_id}/refresh")
async def refresh(draft_id: UUID, request: Request, user: User = Depends(current_user)):
    return await action(request, user, "refund_refresh", lambda client: execute_refund(
        request.app.state.db, request.app.state.settings, user, client, draft_id, refresh=True,
    ))
