import asyncio
from decimal import Decimal, InvalidOperation
from time import monotonic

import httpx


class ShopifyFault(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code, self.status = code, status


SHOP = "query { shop { id myshopifyDomain plan { partnerDevelopment } } }"
ORDER = """
query LexGuardOrder($id: ID!) {
  order(id: $id) {
    id test displayFinancialStatus
    totalPriceSet { shopMoney { amount currencyCode } presentmentMoney { currencyCode } }
    suggestedRefund(suggestFullRefund: true) {
      transactions: suggestedTransactions {
        gateway kind maximumRefundableSet { shopMoney { amount currencyCode } }
        parentTransaction { id test }
      }
    }
  }
}
"""
CREATE = """
mutation LexGuardRefund($input: RefundInput!, $key: String!) {
  refundCreate(input: $input) @idempotent(key: $key) {
    refund { id transactions(first: 100) { nodes { id status kind test } pageInfo { hasNextPage } } }
    userErrors { field message }
  }
}
"""
REFUNDS = """
query LexGuardRefunds($id: ID!) {
  order(id: $id) {
    id test
    refunds { id note transactions(first: 100) { nodes { id status kind test } pageInfo { hasNextPage } } }
  }
}
"""


def paise(money):
    if money.get("currencyCode") != "INR":
        raise ShopifyFault("shopify_currency_unsupported", 422)
    try:
        amount = Decimal(money["amount"]) * 100
        if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
            raise ValueError
        return int(amount)
    except (InvalidOperation, ValueError, KeyError):
        raise ShopifyFault("shopify_invalid_amount", 502) from None


def refund_status(refund):
    transactions = refund.get("transactions", {})
    if transactions.get("pageInfo", {}).get("hasNextPage"):
        return "pending"
    rows = transactions.get("nodes", [])
    if not rows:
        return "pending"
    if any(row.get("test") is not True for row in rows):
        raise ShopifyFault("shopify_test_payment_required")
    if all(row["status"] == "SUCCESS" for row in rows):
        return "succeeded"
    if any(row["status"] in {"FAILURE", "ERROR"} for row in rows):
        return "failed"
    return "pending"


class ShopifyClient:
    def __init__(self, settings, transport=None):
        self.domain = settings.shopify_shop_domain
        self.version = settings.shopify_api_version
        self.token = settings.shopify_admin_access_token.get_secret_value()
        self.client_id = settings.shopify_client_id
        self.client_secret = settings.shopify_client_secret.get_secret_value()
        self.expires_at = 0.0
        self.token_lock = asyncio.Lock()
        self.transport = transport

    async def access_token(self):
        if not self.client_id:
            return self.token
        async with self.token_lock:
            if self.token and monotonic() < self.expires_at:
                return self.token
            try:
                async with httpx.AsyncClient(timeout=15, transport=self.transport, follow_redirects=False) as client:
                    response = await client.post(
                        f"https://{self.domain}/admin/oauth/access_token",
                        data={"grant_type": "client_credentials", "client_id": self.client_id,
                              "client_secret": self.client_secret},
                    )
                    response.raise_for_status()
                    data = response.json()
                    token, lifetime = data.get("access_token"), data.get("expires_in")
                    if not isinstance(token, str) or not token or type(lifetime) is not int or lifetime <= 0:
                        raise ValueError
                    scopes = set(data.get("scope", "").split(","))
                    # Shopify's write_orders scope also includes order reads.
                    if "write_orders" not in scopes:
                        raise ShopifyFault("shopify_order_scopes_required", 403)
                    self.token = token
                    self.expires_at = monotonic() + max(0, lifetime - 60)
                    return token
            except httpx.HTTPStatusError as exc:
                # Match fixed error categories only. Shopify can return an HTML
                # OAuth error page, whose raw body must never reach logs or the UI.
                body = exc.response.text.lower()
                if "missing or invalid client secret" in body:
                    raise ShopifyFault("shopify_invalid_client_secret", 502) from None
                if "app_not_installed" in body:
                    raise ShopifyFault("shopify_app_not_installed", 502) from None
                if "shop_not_permitted" in body:
                    raise ShopifyFault("shopify_organization_mismatch", 502) from None
                raise ShopifyFault("shopify_token_exchange_failed", 502) from None
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise ShopifyFault("shopify_token_exchange_failed", 502) from None

    async def graphql(self, query, variables=None):
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport, follow_redirects=False) as client:
                response = await client.post(
                    f"https://{self.domain}/admin/api/{self.version}/graphql.json",
                    headers={"X-Shopify-Access-Token": await self.access_token()},
                    json={"query": query, "variables": variables or {}},
                )
                if response.status_code in {401, 403}:
                    self.expires_at = 0
                    raise ShopifyFault("shopify_access_denied", 502)
                if response.status_code == 429:
                    raise ShopifyFault("shopify_rate_limited", 503)
                response.raise_for_status()
                if response.headers.get("X-Shopify-API-Version") != self.version:
                    raise ShopifyFault("shopify_api_version_mismatch", 502)
                body = response.json()
                errors = body.get("errors") or []
                if errors:
                    for error in errors:
                        if (
                            error.get("extensions", {}).get("code") == "ACCESS_DENIED"
                            and "not approved to access" in error.get("message", "").lower()
                        ):
                            raise ShopifyFault("shopify_protected_order_access_required", 403)
                    raise ShopifyFault("shopify_request_rejected", 502)
                if not isinstance(body.get("data"), dict):
                    raise ShopifyFault("shopify_request_rejected", 502)
                return body["data"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            # Transport and provider exception bodies can contain private data.
            raise ShopifyFault("shopify_unavailable", 503) from None

    async def check_store(self):
        shop = (await self.graphql(SHOP))["shop"]
        if shop["myshopifyDomain"] != self.domain or shop["plan"]["partnerDevelopment"] is not True:
            raise ShopifyFault("shopify_development_store_required")
        return {"shop_id": shop["id"], "domain": self.domain, "development_store": True}

    async def order(self, order_id):
        order = (await self.graphql(ORDER, {"id": order_id})).get("order")
        if not order:
            raise ShopifyFault("shopify_order_not_found", 404)
        if order["test"] is not True:
            raise ShopifyFault("shopify_test_order_required")
        if order["totalPriceSet"]["presentmentMoney"]["currencyCode"] != "INR":
            raise ShopifyFault("shopify_currency_unsupported", 422)
        paise(order["totalPriceSet"]["shopMoney"])
        return order

    async def create_refund(self, payload, key):
        data = (await self.graphql(CREATE, {"input": payload, "key": key}))["refundCreate"]
        if data.get("userErrors") or not data.get("refund"):
            raise ShopifyFault("shopify_refund_rejected", 422)
        return data["refund"]

    async def find_refund(self, order_id, note, refund_id=None):
        order = (await self.graphql(REFUNDS, {"id": order_id})).get("order")
        if not order or order["test"] is not True:
            raise ShopifyFault("shopify_test_order_required")
        return next((row for row in order["refunds"]
                     if row["id"] == refund_id or (not refund_id and row.get("note") == note)), None)


def refund_payload(order, amount_paise, draft_id):
    if order.get("test") is not True:
        raise ShopifyFault("shopify_test_order_required")
    if amount_paise <= 0 or amount_paise > paise(order["totalPriceSet"]["shopMoney"]):
        raise ShopifyFault("shopify_amount_exceeds_available", 422)
    remaining = amount_paise
    transactions = []
    for candidate in (order.get("suggestedRefund") or {}).get("transactions", []):
        if candidate.get("kind") != "SUGGESTED_REFUND":
            continue
        parent = candidate.get("parentTransaction")
        if not parent or parent.get("test") is not True:
            raise ShopifyFault("shopify_test_payment_required")
        maximum = candidate.get("maximumRefundableSet")
        if not maximum:
            continue
        amount = min(remaining, paise(maximum["shopMoney"]))
        if amount:
            transactions.append({
                "orderId": order["id"], "parentId": parent["id"], "gateway": candidate["gateway"],
                "kind": "REFUND", "amount": f"{Decimal(amount) / 100:.2f}",
            })
            remaining -= amount
        if not remaining:
            break
    if remaining:
        raise ShopifyFault("shopify_amount_exceeds_available", 422)
    return {"orderId": order["id"], "currency": "INR", "notify": False,
            "note": f"LexGuard refund draft {draft_id}", "transactions": transactions}
