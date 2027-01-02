import json
from uuid import uuid4

from sqlalchemy import select
from test_auth import client, login, password_hash  # noqa: F401

from app.db import User
from app.tools.approval_models import ApprovalTask
from app.tools.models import AuditLog, ToolReceipt


async def invoke(http, task_id):
    return await http.post("/mcp/", headers={"Host": "localhost", "Accept": "application/json, text/event-stream"}, json={
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "get_approval_status", "arguments": {"task_id": str(task_id)}},
    })


def payload(result):
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


async def test_approval_status_visibility_and_changes(client, password_hash):  # noqa: F811
    http, app = client
    task_id = uuid4()
    async with app.state.db.sessions.begin() as db:
        requester = await db.scalar(select(User).where(User.display_name == "Agent"))
        tenant = requester.tenant_id
        db.add_all([
            User(tenant_id=tenant, email="reviewer@example.test", display_name="Reviewer", password_hash=password_hash, roles=["billing_lead"], groups=[]),
            User(tenant_id=tenant, email="other-support@example.test", display_name="Other support", password_hash=password_hash, roles=["support_agent"], groups=[]),
            ToolReceipt(tenant_id=tenant, idempotency_key="sample-key", args_hash="a" * 64, result={}),
        ])
        db.add(ApprovalTask(id=task_id, tenant_id=tenant, requester_id=requester.id,
                            request_id=uuid4(), idempotency_key="sample-key", policy_rule="rule",
                            policy_version=1, proposed_args={"order_reference": "order_1", "amount_paise": 150000, "reason": "damaged"},
                            checkpoint={}, status="pending"))
    assert (await invoke(http, task_id)).status_code == 401
    await login(http)
    raw = (await invoke(http, task_id)).json()["result"]
    assert not raw.get("isError"), raw
    pending = payload(raw)
    assert pending["status"] == "pending" and pending["edited_args"] is None
    await login(http, email="other-support@example.test")
    denied = (await invoke(http, task_id)).json()["result"]
    unknown = (await invoke(http, uuid4())).json()["result"]
    assert denied["isError"] and denied["content"] == unknown["content"]
    await login(http, tenant="other")
    assert (await invoke(http, task_id)).json()["result"]["isError"]
    await login(http, email="reviewer@example.test")
    assert payload((await invoke(http, task_id)).json()["result"])["status"] == "pending"
    async with app.state.db.sessions.begin() as db:
        task = await db.get(ApprovalTask, task_id)
        task.status = "approved"
        task.edited_args = {"order_reference": "order_1", "amount_paise": 120000, "reason": "late"}
        task.result = {"draft_id": str(uuid4())}
    await login(http)
    result = payload((await invoke(http, task_id)).json()["result"])
    assert result["status"] == "approved" and result["edited_args"]["amount_paise"] == 120000
    assert result["draft_id"] and "checkpoint" not in result and "idempotency_key" not in result
    async with app.state.db.sessions.begin() as db:
        task = await db.get(ApprovalTask, task_id)
        task.status, task.result, task.edited_args = "rejected", {"status": "rejected"}, None
    assert payload((await invoke(http, task_id)).json()["result"])["status"] == "rejected"
    assert (await invoke(http, "not-a-uuid")).json()["result"]["isError"]
    async with app.state.db.sessions() as db:
        states = await db.scalars(select(AuditLog.approval_state).where(
            AuditLog.tool_name == "get_approval_status", AuditLog.approval_task_id == task_id,
        ))
        assert sorted(states.all()) == ["approved", "pending", "pending", "rejected"]
