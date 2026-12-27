"""Check the live MCP transport using a local development account. No writes."""

import asyncio
import json
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    base = os.environ.get("POLICYGUARD_URL", "http://localhost:5173").rstrip("/")
    accounts = json.loads(Path(".local/credentials.json").read_text(encoding="utf-8"))
    account = next((a for a in accounts if "support_agent" in a["roles"]), None)
    if not account:
        raise SystemExit("A local support agent account is required")
    async with httpx.AsyncClient(headers={"Origin": base}, timeout=30) as http:
        response = await http.post(f"{base}/api/auth/login", json={
            "tenant": account["tenant"], "email": account["email"], "password": account["password"],
        })
        response.raise_for_status()
        async with streamable_http_client(f"{base}/mcp/", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("get_refund_policy", {})
                if result.isError:
                    raise SystemExit("Refund policy tool failed. Check the business seed.")
                print(f"MCP ready. {len(tools.tools)} tools listed and refund policy read succeeded.")
        await http.post(f"{base}/api/auth/logout")


if __name__ == "__main__":
    asyncio.run(main())
