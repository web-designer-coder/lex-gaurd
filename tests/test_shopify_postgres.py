import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select, update
from test_shopify import ShopifyFixture, settings

from app.auth import current_user
from app.db import Database, Tenant, User
from app.main import create_app
from app.refund_policies import RefundPolicyVersion
from app.shopify.client import ShopifyFault
from app.shopify.models import ShopifyOrder, ShopifyRefund
from app.shopify.service import execute_refund, import_order
from app.tools.approval_router import Decision
from app.tools.approvals import decide
from app.tools.models import AuditLog, RefundDraft
from app.tools.service import execute

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="Requires migrated PostgreSQL")


@pytest.fixture
async def merchant():
    database = Database(os.environ["TEST_POSTGRES_URL"])
    async with database.sessions.begin() as db:
        tenant = Tenant(slug="shop-" + str(uuid4()), name="Shop fixture")
        other = Tenant(slug="other-" + str(uuid4()), name="Other fixture")
        db.add_all([tenant, other])
        await db.flush()
        agent = User(tenant_id=tenant.id, email="agent@example.test", display_name="Agent", roles=["support_agent"], groups=[])
        reviewer = User(tenant_id=tenant.id, email="reviewer@example.test", display_name="Reviewer", roles=["billing_lead"], groups=[])
        outsider = User(tenant_id=other.id, email="outsider@example.test", display_name="Outsider", roles=["admin"], groups=[])
        db.add_all([agent, reviewer, outsider])
        await db.flush()
    config = settings().model_copy(update={
        "database_url": os.environ["TEST_POSTGRES_URL"], "shopify_tenant_slug": tenant.slug,
    })
    try:
        yield database, config, agent, reviewer, outsider
    finally:
        await database.engine.dispose()


async def draft(database, config, user, amount):
    return await execute(database, config.jwt_secret, user, "draft_refund", {
        "order_reference": "shopify_101", "amount_paise": amount, "reason": "damaged",
        "idempotency_key": str(uuid4()),
    })


async def test_policy_versions_govern_new_and_pending_refunds(merchant):
    database, config, agent, reviewer, _ = merchant
    client = ShopifyFixture()
    await import_order(database, config, agent, client, "101")
    old = await draft(database, config, agent, 125000)
    assert old["status"] == "pending_approval" and old["policy_version"] == 1
    async with database.sessions.begin() as db:
        db.add(RefundPolicyVersion(
            tenant_id=agent.tenant_id, version=2, automatic_limit_paise=200000,
            change_note="Raise limit", published_by=reviewer.id,
        ))
    automatic = await draft(database, config, agent, 125000)
    assert automatic["status"] == "draft" and automatic["policy_version"] == 2
    async with database.sessions.begin() as db:
        db.add(RefundPolicyVersion(
            tenant_id=agent.tenant_id, version=3, automatic_limit_paise=0,
            change_note="Review all", published_by=reviewer.id,
        ))
    pending = await draft(database, config, agent, 100)
    assert pending["status"] == "pending_approval" and pending["policy_version"] == 3
    approved = await decide(database, config.jwt_secret, reviewer, UUID(old["approval_task_id"]),
                            "approve", Decision(idempotency_key=str(uuid4())))
    assert approved["policy_version"] == 1
    result = await execute_refund(database, config, reviewer, client, UUID(automatic["draft_id"]))
    assert result["status"] == "succeeded" and result["policy_version"] == 2
    async with database.sessions() as db:
        assert (await db.get(RefundDraft, UUID(approved["draft_id"]))).approval_required
        assert await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.tenant_id == agent.tenant_id, AuditLog.tool_name == "shopify_refund_execute",
            AuditLog.policy_version == 2,
        )) == 1


async def test_import_existing_tools_approval_and_concurrent_timeout_replay(merchant):
    database, config, agent, reviewer, outsider = merchant
    client = ShopifyFixture(timeout_once=True)
    await asyncio.gather(*(import_order(database, config, agent, client, "101") for _ in range(2)))
    read = await execute(database, config.jwt_secret, agent, "get_order", {"reference": "shopify_101"})
    assert read["total_paise"] == 500000
    async with database.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(ShopifyOrder).where(
            ShopifyOrder.tenant_id == agent.tenant_id)) == 1
    proposal = await draft(database, config, agent, 125000)
    assert proposal["status"] == "pending_approval"
    approved = await decide(database, config.jwt_secret, reviewer, UUID(proposal["approval_task_id"]),
                            "approve", Decision(idempotency_key=str(uuid4())))
    draft_id = UUID(approved["draft_id"])
    with pytest.raises(ShopifyFault, match="reviewer_required"):
        await execute_refund(database, config, agent, client, draft_id)
    with pytest.raises(ShopifyFault, match="not_configured"):
        await execute_refund(database, config, outsider, client, draft_id)
    unknown = await execute_refund(database, config, reviewer, client, draft_id)
    assert unknown["status"] == "unknown"
    results = await asyncio.gather(*(execute_refund(database, config, reviewer, client, draft_id) for _ in range(2)))
    assert all(result["status"] == "succeeded" for result in results)
    assert len(client.calls) == 2
    assert client.calls[0] == client.calls[1]
    assert len(client.remote) == 1
    async with database.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.tenant_id == agent.tenant_id, AuditLog.tool_name == "shopify_refund_execute",
        )) == 3


async def test_pending_refresh_and_expired_retry_reconciliation(merchant):
    database, config, agent, reviewer, _ = merchant
    client = ShopifyFixture(pending=True)
    await import_order(database, config, agent, client, "101")
    first = UUID((await draft(database, config, agent, 10000))["draft_id"])
    assert (await execute_refund(database, config, reviewer, client, first))["status"] == "pending"
    second = UUID((await draft(database, config, agent, 10000))["draft_id"])
    with pytest.raises(ShopifyFault, match="other_refund_unsettled"):
        await execute_refund(database, config, reviewer, client, second)
    client.pending = False
    assert (await execute_refund(database, config, reviewer, client, first, refresh=True))["status"] == "succeeded"
    client.timeout_once = True
    assert (await execute_refund(database, config, reviewer, client, second))["status"] == "unknown"
    calls = len(client.calls)
    async with database.sessions.begin() as db:
        await db.execute(update(ShopifyRefund).where(ShopifyRefund.draft_id == second).values(
            created_at=datetime.now(UTC) - timedelta(hours=25),
        ))
    expired = await execute_refund(database, config, reviewer, client, second)
    assert expired["error_code"] == "shopify_retry_window_expired"
    assert len(client.calls) == calls
    assert (await execute_refund(database, config, reviewer, client, second, refresh=True))["status"] == "succeeded"


async def test_large_draft_without_matching_approval_is_blocked(merchant):
    database, config, agent, reviewer, _ = merchant
    client = ShopifyFixture()
    await import_order(database, config, agent, client, "101")
    async with database.sessions.begin() as db:
        forged = RefundDraft(tenant_id=agent.tenant_id, actor_id=agent.id,
                             order_reference="shopify_101", amount_paise=200000, reason="other")
        db.add(forged)
        await db.flush()
    with pytest.raises(ShopifyFault, match="approval_required"):
        await execute_refund(database, config, reviewer, client, forged.id)
    assert not client.calls


async def test_http_import_proposal_and_refund_lifecycle(merchant, monkeypatch):
    database, config, agent, reviewer, outsider = merchant
    client = ShopifyFixture(pending=True)
    app = create_app(config)
    app.state.db = database
    app.state.telemetry = None
    app.state.redis = None
    identity = [agent]

    async def actor():
        return identity[0]

    @asynccontextmanager
    async def trace(*args):
        yield

    app.dependency_overrides[current_user] = actor
    monkeypatch.setattr("app.shopify.router.ShopifyClient", lambda settings: client)
    monkeypatch.setattr("app.shopify.router.capture_trace", trace)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as http:
        imported = await http.post("/api/integrations/shopify/orders/import", json={"order_id": "101"})
        assert imported.status_code == 200
        assert imported.json()["reference"] == "shopify_101"
        proposal = await draft(database, config, agent, 10000)
        draft_id = proposal["draft_id"]
        assert (await http.get("/api/integrations/shopify/refunds")).json()["refunds"][0]["id"] == draft_id
        path = f"/api/integrations/shopify/refunds/{draft_id}"
        assert (await http.post(path + "/execute")).status_code == 403
        identity[0] = outsider
        assert (await http.get("/api/integrations/shopify/status")).json() == {"configured": False}
        assert (await http.post(path + "/execute")).status_code == 404
        identity[0] = reviewer
        response = await http.post(path + "/execute")
        assert response.status_code == 200
        assert response.json()["status"] == "pending"
        client.pending = False
        assert (await http.post(path + "/refresh")).json()["status"] == "succeeded"
        assert len(client.calls) == 1
