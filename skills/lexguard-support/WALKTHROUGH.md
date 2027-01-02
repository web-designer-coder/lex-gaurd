# LexGuard synthetic support walkthrough

This walkthrough uses the optional local development fixtures. Acme, its customers, policies, orders and tickets are synthetic examples. They do not connect to Shopify or send payments.

## Prepare the local workspace

1. Start the local deployment and install the skill using the [installation guide](INSTALL.md). Use a development checkout with generated local credentials.
2. Run `docker compose run --rm seed`, then `docker compose run --rm knowledge-seed`, then `docker compose run --rm business-seed`. The identity seed depends on the credentials file. Knowledge indexing can take time on first use.
3. Open `.local/credentials.json` locally. Find two different active Acme accounts, one with `support_agent` and one with `billing_lead`. On a fresh bootstrap these are `rohan@example.test` and `billing@example.test`, with separately generated passwords. Keep the file private and enter passwords only at the login or launcher prompt.
4. Open `http://localhost:5173`, sign in with the support account and inspect Knowledge and Approvals. Open a separate browser session or private window for the billing reviewer. Select the `acme` workspace in both sessions.

If your existing credentials or database do not contain both accounts, use an existing workspace administrator to invite two different people from **Administration → Invite a member**. Assign `support_agent` to the requester and `billing_lead` to the reviewer. Each person accepts their own invitation and sets their own password. Invitation links are credentials. The seeded Acme workspace has no administrator account in a fresh bootstrap, so if its seed accounts are missing, a separate clean development environment is the straightforward option. Creating another workspace alone does not put the Acme fixture records into it.

## Review the sample data

- `order_104` is a delivered synthetic order worth INR 4,500.
- `ticket_104` has the subject “Damaged goods delivery”.
- The support procedure says to record the order number and request photographs of the damage.
- The initial executable refund limit is INR 1,000. Existing workspaces may have a newer policy. Read the active rule before choosing the proposal amount. Do not assume that reseeding resets policies, changes existing users or recreates removed data.

In Knowledge, ask “What evidence should I collect for damaged goods?” Check the displayed source. Then use Tools to read `order_104`, search ticket subjects for `damaged` and read the current refund policy. Ticket search is by subject, so check its returned order reference before calling it related.

## Connect Codex

From the project root, run the connection check with the Acme support account.

```powershell
uv run python -m app.connector_doctor --tenant "acme" --email "rohan@example.test"
```

Use the actual account email if it differs. The command prompts for the password. Then start Codex with the same account.

```powershell
uv run python -m app.connect_codex --tenant "acme" --email "rohan@example.test"
```

The default API and frontend origins are `http://localhost:8000` and `http://localhost:5173`. For other ports or deployments, consult `CONNECT.md`. Start Codex from the project root and ask it to use the `lexguard-support` skill.

Ask the connected agent to inspect `order_104`, search for damaged-goods tickets and read the refund policy. Confirm that the agent reports the returned order, ticket and policy rather than assuming a policy limit.

## Propose and review

1. With the initial policy limit active, ask the agent to prepare a refund of INR 1,500 for `order_104` with reason `damaged`. If the active limit has changed, choose an amount above the current limit that does not exceed the order total. If no such amount exists, an administrator must adjust the policy or use a different suitable order before this review scenario can be demonstrated.
2. Confirm the exact proposal when the agent asks. A new proposal needs its own unique idempotency key. A retry of the same proposal must reuse the same key and arguments.
3. The expected result is `pending_approval` and an approval task ID. Record that ID in the conversation. The proposal has not issued a refund.
4. Ask the agent to check the task using `get_approval_status`. It should report `pending`.
5. In the separate billing reviewer session, open **Approvals**, select the pending proposal and approve, edit and approve, or reject it. The requester cannot review their own request. For the edit example, change the amount to INR 1,200 and approve.
6. Ask the agent to check the same task ID again. An edited approval should report `approved`, the edited amount as `120000` paise and a draft ID. A rejection should report `rejected` and no draft ID.

An approved draft is an internal record. This walkthrough does not execute a Shopify refund. Repeating it creates additional synthetic records. For a new independent demonstration use a new idempotency key. Preserve the old key only when retrying the exact same request. Existing approved or rejected tasks cannot be reset by rerunning the seed commands.

## If something fails

- If readiness fails, run `uv run python -m app.connector_doctor` and inspect the indicated service logs. Readiness combines PostgreSQL, migration-table presence and Redis into one result.
- If login fails, verify workspace, email, password and account status. The launcher session expires under the server's session policy, normally after 30 minutes. Exit and reconnect.
- If `get_approval_status` is absent, rebuild and restart the local API from the current source, then reconnect the agent. An older deployed image will not include the new tool.
- If a reviewer cannot see a task, check the workspace and reviewer role. An unrelated support user cannot inspect another requester's task.
- If indexing fails due to a version conflict, inspect the existing document and job details. Use a new appropriate version rather than overwriting conflicting content.
- If a proposal times out, retain its original arguments and idempotency key. After reconnecting with the same account, retry the exact call. A completed proposal returns the existing receipt. If the key is lost, inspect the existing request in the web app before sending another proposal.
