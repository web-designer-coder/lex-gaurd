# Shopify sandbox integration

LexGuard imports Shopify test orders and sends approved test refunds. The connector rejects merchant trial stores, live orders and real payments.

## Prepare Shopify

1. In the [Dev Dashboard](https://dev.shopify.com/), choose the Partner organization that will own both the store and the app. Check **Stores** for an existing dev store first. A quota warning in a different organization is no reason to delete a store.
2. For a new sandbox, select **Dev**, preview Basic features and enable **Generate test data**. Verify **Settings → General → Store currency** shows INR.
3. In the same organization, open **Apps → Create app**. For this backend-only integration use `https://shopify.dev/apps/default-app-home` as the app URL, disable embedding and leave redirects empty. Request `read_orders,write_orders` in **API access → Scopes**.
4. Release the version if needed and install it on the dev store. Verify the store domain before approving access. Use credentials from this specific app, even if a different organization has an app with the same name.
5. In the app's **Settings → Access requests → Protected customer data**, request **Customer data** (Level 1) for order and refund records. LexGuard does not query names, addresses, phone numbers or email. [Shopify's development-store access instructions](https://shopify.dev/docs/apps/launch/protected-customer-data#request-access-to-protected-customer-data)
6. Check **Orders** for a paid test order. If there is none, use the [test gateway](https://help.shopify.com/en/manual/checkout-settings/test-orders/payments-test-mode) to complete a test checkout in INR. For an approval demo use a captured total above ₹1,000. Copy the numeric ID from the order URL. The displayed order number, such as `#1001`, is a different identifier.

## Configure the backend

For a new Dev Dashboard app, set the domain, API version, workspace, Client ID and Client Secret in the ignored root `.env` file. Before restarting the API, run `python -m scripts.check_shopify <expected-domain>` in the project environment. Supply the exact sandbox domain. The script stops before connecting if the configured domain differs. It checks the development flag, INR, order permissions and recent paid test orders without writing orders or displaying credentials.

| Variable | Value |
| --- | --- |
| SHOPIFY_SHOP_DOMAIN | Canonical development-store domain ending in .myshopify.com, without a URL scheme or path |
| SHOPIFY_CLIENT_ID | Client ID from the app's settings |
| SHOPIFY_CLIENT_SECRET | Client Secret from the app's settings |
| SHOPIFY_API_VERSION | An available stable version, 2026-04 or later |
| SHOPIFY_TENANT_SLUG | Existing LexGuard workspace that owns the connection |

Keep the token on the backend. One configured store maps to one workspace. Other workspaces cannot use it. Restart the API after editing configuration.

LexGuard exchanges the client credentials for an access token and caches it in backend memory. It renews the token before expiry and serializes concurrent token requests. The app and dev store must belong to the same Shopify organization, and the app must be installed with order permissions.

SHOPIFY_ADMIN_ACCESS_TOKEN remains supported for existing token-based setups. With client credentials, leave it empty. Tokens issued by the client credentials grant expire after approximately 24 hours. See [Shopify's client credentials guide](https://shopify.dev/docs/apps/build/authentication-authorization/client-credentials-grant).

```powershell
docker compose up -d --force-recreate --no-deps api
```

The connector checks the store's partnerDevelopment flag, the order's test flag and the parent payments' test flags. The returned API version must match configuration.

The current business policy uses INR. Both store and customer currency must be INR. Currency conversion, item returns, restocking, shipping adjustments and production-store refunds are outside this increment. Amount-only refunds allocate against Shopify's suggested captured payments.

## Workspace journey

1. Open Shopify in the configured workspace and check the connection.
2. Import an existing test order using its numeric Shopify order ID.
3. Select the imported order, enter an amount in paise and a reason, and propose the refund.
4. Amounts up to INR 1,000 become local drafts. Larger proposals enter the existing approval inbox. A separate billing lead or administrator must approve them.
5. Refresh Shopify records after approval. Eligible saved drafts appear for execution.
6. As a billing lead or administrator, confirm the exact draft and send the test refund.
7. If payment processing is pending, refresh its status. The UI reports success only after Shopify transactions succeed.
8. Inspect import, preparation, execution, replay and refresh events in the workspace audit log.

Imported references use shopify_ followed by the numeric ID. They work with the existing get_order and draft_refund tools through the console and MCP. External dispatch uses the Shopify panel/API. Draft creation and approval issue no external payment.

## Retries and reconciliation

Each draft has one persisted execution intent. The exact mutation input, connection, API version and UUID key are saved before dispatch. PostgreSQL order-row locking serializes local actions. Shopify receives the saved key through its idempotent directive.

A timeout is recorded as unknown. Retrying reuses the saved input and key. Pending payments are reconciled through reads. Completed and rejected executions are replayed locally without another mutation.

Shopify retains directive keys for 24 hours. LexGuard blocks mutation retries after that window. Refresh can find an existing refund by its provider ID, or by the unique draft note when the response was lost. An unmatched outcome stays unresolved and needs inspection in Shopify. Other refunds against that order are blocked while an execution is unresolved.

Before preparing a new intent, the connector reads current refundable amounts. It splits the requested amount across eligible captured payments with exact decimal arithmetic. Provider errors and tokens are excluded from audit data. Customer notification email is disabled.

## API

Every route requires authentication and workspace authorization.

| Method and path | Purpose |
| --- | --- |
| GET /api/integrations/shopify/status | Configuration state for this workspace |
| POST /api/integrations/shopify/check | Verify the development store |
| POST /api/integrations/shopify/orders/import | Import by numeric order_id |
| GET /api/integrations/shopify/orders | List up to 50 imported orders |
| GET /api/integrations/shopify/refunds | List up to 50 drafts and execution states |
| POST /api/integrations/shopify/refunds/{draft_id}/execute | Dispatch or replay an eligible draft |
| POST /api/integrations/shopify/refunds/{draft_id}/refresh | Reconcile its external refund |

Support agents see their own drafts. Billing leads and administrators can see and execute workspace drafts. The server rechecks requester access and the approved task above the automatic threshold.

## Verification

Controlled Shopify responses test test flags, INR validation, split payments, version mismatch, GraphQL errors and asynchronous statuses. PostgreSQL tests exercise concurrent imports, existing tools, approvals, exact retry after a lost response, the expired retry window, workspace boundaries and the HTTP lifecycle. Frontend tests cover import, proposal, confirmation and pending-payment messaging.

The 15 existing browser journeys passed with the new section and an unconfigured Shopify connection. The production build and Ruff passed.

Live verification on LexGuard Sandbox used the Northstar workspace through the frontend origin. The connection passed and the other workspace could not see it. A ₹1,200 proposal against paid test order #1003 required approval. LexGuard rejected self-approval, accepted a separate billing lead's approval, and recorded a successful refund. Shopify independently confirmed exactly one successful ₹1,200 test refund. Repeating execution returned the same receipt and the workspace audit showed both success and replay.

The successful order used a Shopify transaction marked as a manual test payment. An API-created order with a simulated Bogus Gateway transaction was rejected at refund time, and Shopify recorded no refund for that order. This run verifies the live Shopify API and LexGuard workflow using a test transaction. Checkout through a payment gateway remains unverified.

The final regression run passed all 78 backend tests with PostgreSQL enabled and all 19 frontend tests. Migration 0007_shopify is applied to the local application. The temporary QA database and containers are removed after verification.

## References

- [Shopify refund creation](https://shopify.dev/docs/api/admin-graphql/latest/mutations/refundCreate)
- [Development-store flag](https://shopify.dev/docs/api/admin-graphql/latest/objects/ShopPlan)
- [Idempotency and the 24-hour retention window](https://shopify.dev/docs/apps/build/apis/graphql-admin/implementing-idempotency)
- [Suggested refund transactions](https://shopify.dev/docs/api/admin-graphql/latest/objects/SuggestedOrderTransaction)
