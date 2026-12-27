# LexGuard demo walkthrough

1. Start the local stack using the [README](README.md) instructions. Open `http://localhost:5173` and interact with the Wave Field.
2. Sign in with the Acme support account from `.local/credentials.json`.
3. Ask “What evidence should I collect for damaged goods?” Open the source citation to review the excerpt.
4. Run `get_refund_policy` in the tool console. Use `get_order` with `order_104` for the sample order.
5. Select `draft_refund` for `order_104`, enter 450000 paise and choose `damaged`. Confirm the write and run it. This creates a pending approval in the local demo database.
6. Sign out and sign in as the Acme billing lead. Open the approval inbox and approve the request. A draft is created without issuing a payment.
7. Sign in as the Northstar admin. Ask a Northstar policy question, open Traces and refresh. Select the query to inspect its span timeline.
8. Open Evaluations and run the deterministic suite. Review category results and any failed case IDs.
9. Open Models to review the monthly ledger and recent gateway metrics. Local extractive mode has no hosted-model samples.

The demo uses synthetic records. The two workspaces have separate data, so the Northstar trace panel shows Northstar activity. See [MODEL_GATEWAY.md](MODEL_GATEWAY.md) for optional hosted operation details.
