"""Create local-only secrets once. Existing configuration is never overwritten."""

import json
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = root / ".env"
credentials = root / ".local" / "credentials.json"
if env.exists() or credentials.exists():
    raise SystemExit("Local configuration already exists. Keep it or move it before bootstrapping.")

db_password = secrets.token_urlsafe(32)
secret = secrets.token_urlsafe(48)
accounts = [
    {
        "tenant": "acme",
        "email": "rohan@example.test",
        "name": "Rohan Mehta",
        "roles": ["support_agent"],
        "groups": ["support"],
        "password": secrets.token_urlsafe(20),
    },
    {
        "tenant": "acme",
        "email": "billing@example.test",
        "name": "Billing Lead",
        "roles": ["billing_lead"],
        "groups": ["billing"],
        "password": secrets.token_urlsafe(20),
    },
    {
        "tenant": "northstar",
        "email": "finance@example.test",
        "name": "Northstar Finance Reviewer",
        "roles": ["billing_lead"],
        "groups": ["billing"],
        "password": secrets.token_urlsafe(20),
    },
    {
        "tenant": "northstar",
        "email": "admin@example.test",
        "name": "Northstar Admin",
        "roles": ["admin"],
        "groups": ["operations"],
        "password": secrets.token_urlsafe(20),
    },
]
credentials.parent.mkdir(exist_ok=True)
credentials.write_text(json.dumps(accounts, indent=2), encoding="utf-8")
env.write_text(
    f"APP_ENV=development\nDB_PASSWORD={db_password}\n"
    f"DATABASE_URL=postgresql+asyncpg://policyguard:{db_password}@localhost:55432/policyguard\n"
    f"REDIS_URL=redis://localhost:56379/0\nJWT_SECRET={secret}\n"
    "PUBLIC_ORIGINS=http://localhost:5173\nCOOKIE_SECURE=false\n",
    encoding="utf-8",
)
print("Created .env and .local/credentials.json. Keep both private.")
