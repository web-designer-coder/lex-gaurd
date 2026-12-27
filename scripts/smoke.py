"""Exercise the running local stack using generated development accounts."""

import argparse
import json
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="http://localhost:5173")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    accounts = json.loads((root / ".local" / "credentials.json").read_text(encoding="utf-8"))
    origin = args.origin.rstrip("/")

    def session():
        return build_opener(HTTPCookieProcessor(CookieJar()))

    def call(client, path, body=None, method="GET"):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(
            origin + path,
            data=data,
            method=method,
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        try:
            with client.open(request, timeout=10) as response:
                payload = response.read()
                return response.status, json.loads(payload) if payload else None
        except HTTPError as exc:
            return exc.code, None

    first = accounts[0]
    second = next(account for account in accounts if account["tenant"] != first["tenant"])
    assert call(session(), "/health/ready")[0] == 200, "Readiness failed"
    clients = [session(), session()]
    identities = []
    for client, account in zip(clients, (first, second), strict=True):
        assert call(client, "/api/auth/me")[0] == 401, "Unauthenticated access allowed"
        status, workspace = call(
            client,
            "/api/auth/login",
            {
                "tenant": account["tenant"],
                "email": account["email"],
                "password": account["password"],
            },
            "POST",
        )
        assert status == 200, f"Login failed with status {status}"
        assert workspace["tenant"]["slug"] == account["tenant"], "Wrong workspace"
        assert call(client, "/api/auth/me")[0] == 200, "Session restore failed"
        status, inbox = call(client, "/api/approvals")
        assert status == 200, f"Approval inbox failed with status {status}"
        assert inbox["can_review"] == bool({"billing_lead", "admin"}.intersection(account["roles"]))
        if not inbox["can_review"]:
            assert all(task["requester_id"] == workspace["user"]["id"] for task in inbox["tasks"])
        usage_status, usage = call(client, "/api/models/usage")
        if "admin" in account["roles"]:
            assert usage_status == 200 and usage["spent_microusd"] >= 0, "Usage unavailable"
        else:
            assert usage_status == 403, "Non-admin accessed workspace spending"
        identities.append(workspace["tenant"]["id"])
    assert identities[0] != identities[1], "Workspace identities overlap"
    for client in clients:
        assert call(client, "/api/auth/logout", method="POST")[0] == 204, "Logout failed"
        assert call(client, "/api/auth/me")[0] == 401, "Session was not revoked"
    print("Smoke checks passed for both workspaces.")


if __name__ == "__main__":
    main()
