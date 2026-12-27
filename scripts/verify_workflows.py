"""Verify normal workspace flows through the local web proxy using demo accounts."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx

BASE = "http://localhost:5173"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exercise-draft", action="store_true",
                        help="Create and approve a synthetic refund draft in the local demo database")
    args = parser.parse_args()
    accounts = json.loads(Path(".local/credentials.json").read_text(encoding="utf-8"))

    @contextmanager
    def login(role):
        account = next(a for a in accounts if role in a["roles"])
        client = httpx.Client(base_url=BASE, headers={"Origin": BASE}, timeout=90)
        try:
            response = client.post("/api/auth/login", json={
                "tenant": account["tenant"], "email": account["email"], "password": account["password"],
            })
            response.raise_for_status()
            try:
                yield client
            finally:
                client.post("/api/auth/logout").raise_for_status()
        finally:
            client.close()

    def call(client, path, body=None):
        response = client.get(path) if body is None else client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    with httpx.Client(base_url=BASE, timeout=10) as client:
        assert call(client, "/health/ready")["status"] == "ready"
    with login("support_agent") as support, login("billing_lead") as lead, login("admin") as admin:
        assert call(support, "/api/auth/me")["user"]["roles"]
        print("Workspace session and readiness passed")
        answer = call(support, "/api/knowledge/query", {
            "question": "How long after delivery can a customer request a refund?",
        })
        assert answer["status"] == "answered" and answer["sources"]
        print("Cited retrieval passed")
        catalog = call(support, "/api/tools/catalog")
        assert any(tool["name"] == "get_refund_policy" for tool in catalog["tools"])
        call(support, "/api/tools/invoke", {"name": "get_refund_policy", "arguments": {}})
        print("Tool catalog and invocation passed")
        call(lead, "/api/approvals?status=pending")
        if args.exercise_draft:
            receipt = call(support, "/api/tools/invoke", {"name": "draft_refund", "arguments": {
                "order_reference": "order_104", "amount_paise": 450000, "reason": "damaged",
                "idempotency_key": str(uuid4()),
            }})["result"]
            assert receipt["status"] == "pending_approval"
            task_id = receipt["approval_task_id"]
            inbox = call(lead, "/api/approvals?status=pending")
            assert any(task["id"] == task_id for task in inbox["tasks"])
            result = call(lead, f"/api/approvals/{task_id}/approve", {"idempotency_key": str(uuid4())})
            assert result["result"]["approval_state"] == "approved"
            print("Synthetic draft approval passed")
        usage = call(admin, "/api/models/usage")
        metrics = call(admin, "/api/models/metrics")
        assert usage["budget_microusd"] >= 0 and metrics["window_hours"] == 24
        print("Model spending and performance endpoints passed")


if __name__ == "__main__":
    main()
