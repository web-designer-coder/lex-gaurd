import asyncio
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.shopify.client import ShopifyClient, ShopifyFault, paise, refund_payload, refund_status
from scripts.check_shopify import ACCESS, ORDERS, check


class ShopifyFixture:
    domain = "lexguard-fixture.myshopify.com"
    version = "2026-10"

    def __init__(self, timeout_once=False, pending=False):
        self.timeout_once, self.pending = timeout_once, pending
        self.calls = []
        self.remote = {}

    async def check_store(self):
        return {"shop_id": "gid://shopify/Shop/1", "development_store": True}

    async def order(self, external_id):
        return order()

    async def create_refund(self, payload, key):
        self.calls.append((deepcopy(payload), key))
        remote = {"id": "gid://shopify/Refund/" + key, "note": payload["note"],
                  "transactions": {"nodes": [{"status": "PENDING" if self.pending else "SUCCESS", "test": True}]}}
        self.remote[key] = remote
        if self.timeout_once:
            self.timeout_once = False
            raise ShopifyFault("shopify_unavailable", 503)
        return remote

    async def find_refund(self, external_id, note, refund_id=None):
        remote = next((row for row in self.remote.values()
                       if row["id"] == refund_id or (not refund_id and row["note"] == note)), None)
        if remote and not self.pending:
            remote["transactions"]["nodes"][0]["status"] = "SUCCESS"
        return remote


def settings(**changes):
    return Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32,
                    shopify_shop_domain="lexguard-fixture.myshopify.com",
                    shopify_admin_access_token="fixture-token", shopify_api_version="2026-10",
                    shopify_tenant_slug="fixture", **changes)


def order():
    return {
        "id": "gid://shopify/Order/101", "test": True, "displayFinancialStatus": "PAID",
        "totalPriceSet": {"shopMoney": {"amount": "5000.00", "currencyCode": "INR"},
                          "presentmentMoney": {"currencyCode": "INR"}},
        "suggestedRefund": {"transactions": [
            {"kind": "SUGGESTED_REFUND", "gateway": "bogus",
             "parentTransaction": {"id": "gid://shopify/OrderTransaction/201", "test": True},
             "maximumRefundableSet": {"shopMoney": {"amount": "1000.00", "currencyCode": "INR"}}},
            {"kind": "SUGGESTED_REFUND", "gateway": "bogus",
             "parentTransaction": {"id": "gid://shopify/OrderTransaction/202", "test": True},
             "maximumRefundableSet": {"shopMoney": {"amount": "4000.00", "currencyCode": "INR"}}},
        ]},
    }


def test_shopify_config_requires_workspace_and_canonical_domain():
    with pytest.raises(ValidationError):
        Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32,
                 shopify_admin_access_token="private-fixture-token")
    for domain in ("https://store.myshopify.com", "store.myshopify.com.evil.invalid", "127.0.0.1", "storeXmyshopifyYcom"):
        values = settings().model_dump()
        values["shopify_shop_domain"] = domain
        with pytest.raises(ValidationError):
            Settings(**values)
    assert "fixture-token" not in repr(settings())


@pytest.mark.parametrize(("dev", "currency", "scope", "expected"), [
    (False, "INR", "write_orders", "development_store_required"),
    (True, "USD", "write_orders", "currency_unsupported"),
    (True, "INR", "read_orders", "order_scopes_required"),
    (True, "INR", "write_orders", None),
])
async def test_read_only_shopify_preflight(dev, currency, scope, expected):
    from unittest.mock import AsyncMock

    client = ShopifyClient(settings())
    rows = [order()]

    async def respond(query):
        assert "mutation" not in query
        if query == ACCESS:
            return {"shop": {"currencyCode": currency},
                    "currentAppInstallation": {"accessScopes": [{"handle": scope}]}}
        if query == ORDERS:
            return {"orders": {"nodes": rows}}
        return {"shop": {"id": "gid://shopify/Shop/1", "myshopifyDomain": client.domain,
                         "plan": {"partnerDevelopment": dev}}}

    client.graphql = AsyncMock(side_effect=respond)
    if expected:
        with pytest.raises(ShopifyFault, match=expected):
            await check(client)
        assert all(call.args[0] != ORDERS for call in client.graphql.await_args_list)
        return
    assert await check(client)
    rows[0]["test"] = False
    assert not await check(client)
    rows.clear()
    assert not await check(client)


def test_exact_paise_and_refund_splitting():
    draft = uuid4()
    payload = refund_payload(order(), 150001, draft)
    assert [row["amount"] for row in payload["transactions"]] == ["1000.00", "500.01"]
    assert payload["note"] == f"LexGuard refund draft {draft}"
    assert payload["notify"] is False
    assert all(row["kind"] == "REFUND" for row in payload["transactions"])
    with pytest.raises(ShopifyFault, match="exceeds_available"):
        refund_payload(order(), 500001, draft)
    for amount in ("NaN", "-1", "1.001"):
        with pytest.raises(ShopifyFault):
            paise({"amount": amount, "currencyCode": "INR"})
    with pytest.raises(ShopifyFault, match="currency_unsupported"):
        paise({"amount": "10", "currencyCode": "USD"})


def test_non_test_orders_and_payments_are_blocked():
    remote = deepcopy(order())
    remote["test"] = False
    with pytest.raises(ShopifyFault, match="test_order_required"):
        refund_payload(remote, 1000, uuid4())
    remote = order()
    remote["suggestedRefund"]["transactions"][0]["parentTransaction"]["test"] = False
    with pytest.raises(ShopifyFault, match="test_payment_required"):
        refund_payload(remote, 1000, uuid4())


async def test_graphql_reports_protected_order_access_denial():
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200,
        headers={"X-Shopify-API-Version": "2026-10"},
        json={"data": {"orders": None}, "errors": [
            {"message": "This app is not approved to access the Order object.",
             "extensions": {"code": "ACCESS_DENIED"}},
        ]},
    ))
    client = ShopifyClient(settings(), transport=transport)
    with pytest.raises(ShopifyFault, match="shopify_protected_order_access_required"):
        await client.graphql(ORDERS)


@pytest.mark.parametrize("states,expected", [
    (["SUCCESS"], "succeeded"), (["PENDING"], "pending"),
    (["SUCCESS", "FAILURE"], "failed"), ([], "pending"),
])
def test_async_payment_state_is_not_mistaken_for_success(states, expected):
    assert refund_status({"transactions": {"nodes": [
        {"status": state, "test": True} for state in states
    ]}}) == expected


async def test_graphql_transport_and_mutation_contract():
    calls = []
    def respond(request):
        import json
        payload = json.loads(request.content)
        calls.append(payload)
        assert request.headers["X-Shopify-Access-Token"] == "fixture-token"
        assert request.url.host == "lexguard-fixture.myshopify.com"
        if "LexGuardRefund(" in payload["query"]:
            data = {"refundCreate": {"refund": {"id": "gid://shopify/Refund/1"}, "userErrors": []}}
        else:
            data = {"shop": {"id": "shop", "myshopifyDomain": request.url.host,
                             "plan": {"partnerDevelopment": True}}}
        return httpx.Response(200, json={"data": data}, headers={"X-Shopify-API-Version": "2026-10"})
    client = ShopifyClient(settings(), httpx.MockTransport(respond))
    assert (await client.check_store())["development_store"]
    key = str(uuid4())
    payload = refund_payload(order(), 1000, key)
    await client.create_refund(payload, key)
    assert "@idempotent(key: $key)" in calls[-1]["query"]
    assert calls[-1]["variables"] == {"input": payload, "key": key}


@pytest.mark.parametrize("body,version,code", [
    ({"data": {"shop": {"plan": {"partnerDevelopment": False},
                       "myshopifyDomain": "lexguard-fixture.myshopify.com"}}}, "2026-10", "development_store_required"),
    ({"errors": [{"message": "private-fixture-data"}]}, "2026-10", "request_rejected"),
    ({"data": {}}, "2025-10", "version_mismatch"),
])
async def test_graphql_failures_do_not_expose_provider_details(body, version, code):
    client = ShopifyClient(settings(), httpx.MockTransport(lambda request: httpx.Response(
        200, json=body, headers={"X-Shopify-API-Version": version},
    )))
    with pytest.raises(ShopifyFault, match=code) as exc:
        await client.check_store()
    assert "private-fixture-data" not in str(exc.value)


async def test_client_credentials_single_flight_and_expiry_renewal():
    values = settings().model_dump()
    values.update(shopify_admin_access_token="", shopify_client_id="fixture-client",
                  shopify_client_secret="fixture-secret")
    config = Settings(**values)
    issued = []

    def respond(request):
        if request.url.path.endswith("/oauth/access_token"):
            assert request.headers["content-type"].startswith("application/x-www-form-urlencoded")
            issued.append(request)
            return httpx.Response(200, json={
                "access_token": "issued-fixture-token", "expires_in": 86399, "scope": "write_orders",
            })
        assert request.headers["X-Shopify-Access-Token"] == "issued-fixture-token"
        return httpx.Response(200, headers={"X-Shopify-API-Version": config.shopify_api_version},
                              json={"data": {"shop": {"id": "shop", "myshopifyDomain": config.shopify_shop_domain,
                                                     "plan": {"partnerDevelopment": True}}}})
    client = ShopifyClient(config, httpx.MockTransport(respond))
    await asyncio.gather(*(client.check_store() for _ in range(3)))
    assert len(issued) == 1
    client.expires_at = 0
    await client.check_store()
    assert len(issued) == 2


async def test_client_credentials_errors_are_sanitized():
    values = settings().model_dump()
    values.update(shopify_admin_access_token="", shopify_client_id="fixture-client",
                  shopify_client_secret="private-client-secret")
    config = Settings(**values)
    client = ShopifyClient(config, httpx.MockTransport(lambda request: httpx.Response(
        400, json={"error": "private-client-secret"},
    )))
    with pytest.raises(ShopifyFault, match="token_exchange_failed") as exc:
        await client.check_store()
    assert "private-client-secret" not in str(exc.value)


async def test_html_oauth_error_returns_a_safe_actionable_category():
    values = settings().model_dump()
    values.update(shopify_admin_access_token="", shopify_client_id="fixture-client",
                  shopify_client_secret="private-client-secret")
    client = ShopifyClient(Settings(**values), httpx.MockTransport(lambda request: httpx.Response(
        400, text="<title>Oauth error invalid_request</title>Missing or invalid client secret",
    )))
    with pytest.raises(ShopifyFault, match="shopify_invalid_client_secret"):
        await client.check_store()


async def test_uninstalled_app_is_reported_without_echoing_oauth_html():
    values = settings().model_dump()
    values.update(shopify_admin_access_token="", shopify_client_id="fixture-client",
                  shopify_client_secret="fixture-secret")
    client = ShopifyClient(Settings(**values), httpx.MockTransport(lambda request: httpx.Response(
        400, text="<title>Oauth error app_not_installed</title>The application is not installed on this shop.",
    )))
    with pytest.raises(ShopifyFault, match="shopify_app_not_installed"):
        await client.check_store()
