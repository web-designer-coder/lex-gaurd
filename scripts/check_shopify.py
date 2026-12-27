"""Read-only Shopify preflight. Run from the repository root with python -m scripts.check_shopify."""

import argparse
import asyncio

from pydantic import ValidationError

from app.config import Settings
from app.shopify.client import ShopifyClient, ShopifyFault

ACCESS = """
query LexGuardAccess {
  shop { currencyCode }
  currentAppInstallation { accessScopes { handle } }
}
"""

ORDERS = """
query LexGuardTestOrders {
  orders(first: 10, query: "test:true financial_status:paid", sortKey: CREATED_AT, reverse: true) {
    nodes { test displayFinancialStatus totalPriceSet { presentmentMoney { currencyCode } } }
  }
}
"""


async def check(client):
    # Check the verified domain and development flag before reading order metadata.
    await client.check_store()
    access = await client.graphql(ACCESS)
    if access["shop"]["currencyCode"] != "INR":
        raise ShopifyFault("shopify_currency_unsupported")
    scopes = access["currentAppInstallation"]["accessScopes"]
    if not any(scope["handle"] == "write_orders" for scope in scopes):
        raise ShopifyFault("shopify_order_scopes_required")
    orders = (await client.graphql(ORDERS))["orders"]["nodes"]
    return any(
        row["test"] is True
        and row["displayFinancialStatus"] == "PAID"
        and row["totalPriceSet"]["presentmentMoney"]["currencyCode"] == "INR"
        for row in orders
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain", help="Expected sandbox domain, without https://")
    args = parser.parse_args()
    try:
        settings = Settings()
        if not settings.shopify_shop_domain or settings.shopify_shop_domain != args.domain:
            raise SystemExit("Expected sandbox differs from configuration. No request sent.")
        paid = asyncio.run(check(ShopifyClient(settings)))
    except ValidationError:
        raise SystemExit("Invalid backend configuration. No request sent.") from None
    except ShopifyFault as exc:
        raise SystemExit(f"Shopify check failed: {exc.code}") from None
    except (KeyError, TypeError, AttributeError):
        raise SystemExit("Unexpected Shopify response. Check the configured API version.") from None
    print("Development store, API version, INR, order access and write scope verified.")
    if paid:
        print("Found a paid INR test order. Refund eligibility still requires a test payment.")
    else:
        print("No paid INR test order in the sample. Complete a test checkout before importing.")


if __name__ == "__main__":
    main()
