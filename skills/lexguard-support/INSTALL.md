# Install the LexGuard connector on Windows

The connector runs in Codex CLI and connects to a LexGuard deployment you operate. This guide uses Windows PowerShell and Docker Compose. Codex CLI 0.148.0 is the verified client version.

## Prerequisites

- Docker Desktop with a running Linux container engine, Git if cloning, Python 3.12 or newer, `uv` and Codex CLI.
- Your own running LexGuard deployment. The application source is in the GitHub repository `web-designer-coder/lex-gaurd`. Use a source version that includes `app/connect_codex.py` and `app/connector_doctor.py`. Run the commands below from the application root containing `compose.yml` and `pyproject.toml`.
- A working Codex sign-in and model configuration for interactive use. The local deployment and connection checks require no paid model calls or Shopify account. Interactive use follows your Codex account's limits and billing.
- Free loopback ports `5173` and `8000` for the web app and API. Compose also publishes PostgreSQL on `55432` and Redis on `56379` by default. First-time downloads require network access.

```powershell
docker info --format '{{.ServerVersion}}'
docker compose version
python --version
uv --version
codex --version
```

## Start LexGuard

For a fresh local checkout, generate the development configuration once. For a checkout that already has configuration, keep its `.env` and `.local/credentials.json` and skip `bootstrap.py`.

```powershell
python scripts/bootstrap.py
uv sync --frozen
docker compose up -d --build --wait
uv run python -m app.connector_doctor
```

Compose applies database migrations before starting the API. When ready, the diagnostic reports `PASS API process` and `PASS Dependency readiness`. `SKIP Authenticated MCP` is expected before you supply an account. Keep `.env` and the generated credentials file private.

## Create an account or use sample data

1. For your own workspace, open [the local web app](http://localhost:5173) and choose **Login → Create a workspace**. Enter a company name, a unique workspace code, your name, email and password. LexGuard assigns the first member the administrator role. Remember the workspace code and email for the launcher.
2. To give a support agent access, use **Administration → Invite a member** and assign **Support agent**. For refunds that need review, give a separate member the **Billing lead** role. Each member opens their own invitation link and creates an account.
3. A new workspace has no orders or tickets. You can read its active refund rule immediately. To try order lookup, refund proposals and review with prepared records, follow the [synthetic walkthrough](WALKTHROUGH.md) and use its Acme support and reviewer accounts. Those fixtures are development examples.

## Use the skill through Agensi

Set up Agensi's agent connection in Codex and add the free **LexGuard Support Operations Connector** to your Agensi library. Set up your own LexGuard deployment from the repository named above. Run the connection check and launcher in the next section from the application root. The launcher adds the LexGuard connection to this Codex session and uses your existing Codex configuration for the Agensi connection. Ask Agensi to load the skill by its listing name in that session. Both connections are needed for this route.

The ZIP is the creator's submission package. Agensi delivers its copy of the skill to the agent during use.

## Install a local copy from source or a test ZIP

From the application root, copy the supplied `lexguard-support` directory into the project's `.agents/skills` directory. The command below keeps an existing copy in place.

For local release testing, extract the test ZIP with `python -m zipfile -e '<path-to-zip>' '<staging-directory>'`. Replace the copy command's source path with `<staging-directory>/lexguard-support`, the extracted folder containing `SKILL.md`. The application source and deployment are separate prerequisites.

```powershell
New-Item -ItemType Directory -Path '.agents/skills' -Force | Out-Null
if (Test-Path -LiteralPath '.agents/skills/lexguard-support') {
    Write-Output 'The skill already exists. Keep it or move it aside before updating.'
} else {
    Copy-Item -LiteralPath 'skills/lexguard-support' -Destination '.agents/skills/lexguard-support' -Recurse
}
```

Start Codex from this project root after installing the skill. The project scope keeps the skill available within this checkout.

## Check the connection and try the first workflow

Replace the placeholders with your workspace code and the email you use to sign in. Enter your password only at the launcher prompt.

```powershell
uv run python -m app.connector_doctor --tenant '<workspace-code>' --email '<your-email>'
uv run python -m app.connect_codex --tenant '<workspace-code>' --email '<your-email>'
```

The first command checks service health, signs in, discovers tools and revokes its test session. Run the second after the check succeeds. It launches Codex with the connection for that session. For a custom address, see the [connection settings](CONNECT.md).

In Codex, try “Use the `$lexguard-support` skill to read the active LexGuard refund policy. Tell me its version, automatic draft limit in INR and when a reviewer is needed.” This read works in a newly created workspace. With the sample data loaded, also try “Look up `order_104` using LexGuard and summarize its status and total.”

When Codex asks to allow a refund proposal or ticket update, check the tool name and arguments against the operation you confirmed. A Codex approval lets the tool run. Any refund proposal that requires independent review still goes to the LexGuard Approvals inbox.

## Troubleshoot setup

| Symptom | What to check |
| --- | --- |
| Docker cannot connect to its engine | Start Docker Desktop, wait for the Linux engine to finish starting and retry `docker info`. |
| Bootstrap reports existing configuration | Use the local configuration you already have. For a fresh demo database, use a separate checkout and a distinct Compose project with available host ports. |
| A port is already in use | Stop the process using that port or set `DB_HOST_PORT` or `REDIS_HOST_PORT` in `.env` for a database port conflict. Ports `8000` and `5173` are fixed in the default Compose file. If you remap them, pass the actual API and frontend origins to the launcher and allow them in `MCP_ALLOWED_HOSTS` and `PUBLIC_ORIGINS`. |
| API readiness fails | Run `docker compose ps -a` and `docker compose logs --tail 60 migrate api db redis`. Resolve the service or migration failure, then rerun `docker compose up -d --build --wait`. |
| Authentication or MCP discovery fails | Sign in to the web app with the same workspace and email, then rerun the diagnostic with those account details. Verify the API address, frontend origin and allowed MCP hosts if the deployment uses custom addresses. |
| Codex cannot find the skill | Confirm `.agents/skills/lexguard-support/SKILL.md` exists, then restart Codex from the application root. |
| A write needs approval but Codex refuses to prompt | Check whether the session has approvals set to `never`. If your environment permits it, use a session that can prompt for confirmation. |
| A session expired or the connection dropped during a write | Relaunch with the same workspace and account. Preserve the original tool arguments and idempotency key before retrying. See [error handling](SKILL.md#errors-and-interruptions). |

## Disconnect or remove the connector

1. Exit the Codex process started by the launcher. The launcher attempts to revoke that session. If it reports a logout failure, the session expires under the server's session policy.
2. To remove the project skill, move `.agents/skills/lexguard-support` outside `.agents/skills`, or remove that copy in File Explorer. The launcher supplies its MCP settings per process, so there is no saved entry to remove unless you added one separately. If you did, use `codex mcp remove` with the name you configured.
3. To stop the local deployment, run `docker compose stop` from its application root. This retains the database and sample records for a later restart.
