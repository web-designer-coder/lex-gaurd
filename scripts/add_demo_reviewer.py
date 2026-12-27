"""Add the separate development reviewer to existing local credentials."""

import json
import secrets
from pathlib import Path


def main():
    path = Path(__file__).resolve().parents[1] / ".local" / "credentials.json"
    accounts = json.loads(path.read_text(encoding="utf-8"))
    if not any(a["tenant"] == "northstar" and "billing_lead" in a["roles"] for a in accounts):
        accounts.append({
            "tenant": "northstar", "email": "finance@example.test",
            "name": "Northstar Finance Reviewer", "roles": ["billing_lead"],
            "groups": ["billing"], "password": secrets.token_urlsafe(20),
        })
        path.write_text(json.dumps(accounts, indent=2), encoding="utf-8")
    print("Reviewer credentials ready. Run the development identity seed to provision the account.")


if __name__ == "__main__":
    main()
