import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import event, select, update
from sqlalchemy.exc import OperationalError
from test_auth import client, login, password_hash  # noqa: F401

from app.db import LoginSession, User
from app.tools.models import Order, RefundDraft, ToolReceipt

REFUND = {
    "order_reference": "workflow-test-order",
    "amount_paise": 50000,
    "reason": "damaged",
    "idempotency_key": "workflow-test-operation",
}


async def draft(http, **changes):
    return await http.post(
        "/mcp/",
        headers={"Host": "localhost", "Accept": "application/json, text/event-stream"},
        json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "draft_refund", "arguments": REFUND | changes},
        },
    )


def assert_error(response, code):
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["isError"] and result["content"][0]["text"].endswith(code)


def receipt(response):
    assert response.status_code == 200
    result = response.json()["result"]
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


async def seed_order(db):
    async with db.sessions.begin() as session:
        requester = await session.scalar(select(User).where(User.display_name == "Agent"))
        session.add(Order(tenant_id=requester.tenant_id, reference=REFUND["order_reference"],
                          total_paise=150000, status="delivered"))
    return requester.id


async def test_refund_errors_and_retry_after_reconnect(client):  # noqa: F811
    http, app = client
    db = app.state.db
    requester = await seed_order(db)
    await login(http)

    assert_error(await draft(http, order_reference="unknown-order"), "not_found")
    assert_error(await draft(http, amount_paise=-1), "invalid_arguments")
    assert_error(await draft(http, amount_paise=150001), "amount_exceeds_order")
    async with db.sessions() as session:
        assert (await session.scalars(select(RefundDraft))).all() == []
        assert (await session.scalars(select(ToolReceipt))).all() == []

    first = receipt(await draft(http))
    assert first["status"] == "draft"
    async with db.sessions.begin() as session:
        await session.execute(update(LoginSession).where(LoginSession.user_id == requester).values(
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        ))
    assert (await draft(http)).status_code == 401
    assert (await login(http)).status_code == 200
    assert receipt(await draft(http)) == first
    assert_error(await draft(http, amount_paise=60000), "idempotency_conflict")

    async with db.sessions.begin() as session:
        await session.execute(update(User).where(User.id == requester).values(roles=[]))
        assert len((await session.scalars(select(RefundDraft))).all()) == 1
        assert len((await session.scalars(select(ToolReceipt))).all()) == 1
    assert_error(await draft(http), "forbidden")


async def test_database_failure_rolls_back_and_preserves_retry_key(client, caplog):  # noqa: F811
    http, app = client
    db = app.state.db
    await seed_order(db)
    await login(http)

    def fail_audit(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.lower().startswith("insert into audit_logs"):
            raise OperationalError("synthetic-private-query", {}, RuntimeError("synthetic-private-db"))

    event.listen(db.engine.sync_engine, "before_cursor_execute", fail_audit)
    try:
        response = await draft(http)
        assert_error(response, "service_unavailable")
        assert "synthetic-private" not in response.text + caplog.text
        assert "Could not record tool failure" in caplog.text
    finally:
        event.remove(db.engine.sync_engine, "before_cursor_execute", fail_audit)

    async with db.sessions() as session:
        assert (await session.scalars(select(RefundDraft))).all() == []
        assert (await session.scalars(select(ToolReceipt))).all() == []
    first = receipt(await draft(http))
    assert receipt(await draft(http)) == first


async def test_identity_database_failure_returns_sanitized_503(client, caplog):  # noqa: F811
    http, app = client
    engine = app.state.db.engine.sync_engine
    await login(http)

    def fail_query(_conn, _cursor, _statement, _params, _context, _executemany):
        raise OperationalError("synthetic-private-query", {}, RuntimeError("synthetic-private-db"))

    event.listen(engine, "before_cursor_execute", fail_query)
    try:
        response = await draft(http)
    finally:
        event.remove(engine, "before_cursor_execute", fail_query)
    assert response.status_code == 503
    assert response.json() == {"detail": "service_unavailable"}
    assert "synthetic-private" not in response.text + caplog.text
