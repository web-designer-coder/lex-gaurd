# Scoped business tools

## Transport and access

The stateless Streamable HTTP MCP endpoint is [http://localhost:5173/mcp/](http://localhost:5173/mcp/). It resolves the current identity on every request. Clients can use an existing OIDC bearer token with the configured issuer and audience. Local development clients can sign in through `/api/auth/login` and send the resulting session cookie and trusted `Origin` header. Use TLS and configure `MCP_ALLOWED_HOSTS` and `PUBLIC_ORIGINS` for deployed hosts. The endpoint rejects untrusted hosts and origins.

The browser tool console and `POST /api/tools/invoke` use the same execution path as MCP. `GET /api/tools/catalog` returns the caller's available tools and their JSON schemas. The caller cannot supply a tenant ID or SQL. The server checks roles on each invocation.

Tool results can contain untrusted text. The gateway withholds ticket subjects and policy summaries matching known instruction markers. MCP also applies local PII screening to those free-text fields before returning them to clients. Structured references, amounts and statuses remain available for tool workflows.

| Tool | Behavior |
| --- | --- |
| `get_order` | Read one order by reference |
| `search_tickets` | Literal subject search, at most 50 rows |
| `get_refund_policy` | Read the current workspace policy |
| `draft_refund` | Create a draft up to ₹1,000 or request approval above ₹1,000, within the order total |
| `update_ticket` | Update one ticket's status |

The current roles are `support_agent`, `billing_lead` and `admin`. They have access to the listed tools within their own workspace. All amounts use integer paise. Approval authorizes creation of a draft record.

## Refund approvals

- At 100,000 paise or below, a valid request creates the draft immediately. Above that threshold, the response is `pending_approval` and includes an `approval_task_id`.
- `GET /api/approvals?status=pending` lists visible tasks. Use `approved` or `rejected` for history. `GET /api/approvals/{id}` opens an individual task. Requesters see their own tasks. Billing leads and admins can review tasks in their workspace, excluding their own submissions.
- `POST /api/approvals/{id}/approve` and `/reject` take an `idempotency_key`. `/edit` also takes `amount_paise` and `reason` and approves the edited draft in one operation. The order is fixed and the revised amount is checked against the latest order total.
- Reuse the exact key and decision body when retrying. Repeating a successful decision returns its receipt. Replaying the original tool request returns its current status or final draft receipt. A competing decision on a completed task receives HTTP 409.
- To try it locally, sign in to Acme as the seeded support agent, choose `draft_refund` for `order_104`, and submit 450,000 paise. Open the Approval inbox as Acme's seeded billing lead to review it. The development credentials are in the private `.local/credentials.json` file.

## Database boundaries

Read tools use `SET LOCAL ROLE readonly_agent` with a transaction-local tenant setting. PostgreSQL row-level policies constrain the three business read tables. The queries also include explicit tenant predicates and limits. The role has no access to identity, receipt, draft or audit tables. The application connection must be allowed to assume this role. The local Compose database owner has this ability. For deployment, provision separate migration and runtime identities and grant the runtime the required role membership and narrowly scoped table privileges.

Writes require an `idempotency_key`. The key is unique per tenant and bound to the actor, tool and canonical arguments using a keyed hash. Concurrent requests with the same key and arguments return the committed receipt. Reusing a key with different arguments returns a conflict. Failed writes roll back their receipts and changes. Keep the signing secret stable across retries. Rotating it causes existing keys to conflict.

Every authenticated tool invocation reaching the gateway appends an audit record, including denied, invalid and replayed calls. Successful changes and their audit records commit together. Failed transactions are audited separately. Records contain identifiers, a keyed argument hash, outcome and latency, with no raw arguments. A database trigger rejects updates, deletes and truncation. Database owners can alter the schema, so production deployments should also restrict owner access and export audit records to protected storage. Malformed protocol messages and unauthenticated requests do not reach the tool gateway.

## Local data and verification

Run `docker compose run --rm business-seed` after the identity seed to load synthetic orders, tickets and policies. The seed is idempotent and disabled outside development. Use the workspace console to run tools. Administrators can inspect the latest 50 workspace audit records.

Run the MCP client smoke test with `uv run python scripts/mcp_smoke.py` against the running local stack. Run the PostgreSQL integration tests with `TEST_POSTGRES_URL` pointing to a dedicated migrated database. These tests create unique test workspaces and append immutable audit records, so use a disposable database.
