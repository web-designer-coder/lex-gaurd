import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import uvicorn
from sqlalchemy import select
from test_auth import client, login, password_hash  # noqa: F401

from app.auth import COOKIE
from app.connect_codex import COOKIE_ENV, ConnectionFailure, command, connect, origin_url
from app.db import LoginSession, User


@pytest.mark.parametrize("url", ["http://example.com", "https://u:p@example.com", "https://host/path", "https://host?key=1", "http://localhost:0", "http://host:bad"])
def test_invalid_connection_origins(url):
    with pytest.raises(argparse.ArgumentTypeError):
        origin_url(url)


def test_configuration_has_no_credential():
    args = command("codex", "http://localhost:8000", "http://localhost:5173")
    parsed = tomllib.loads("\n".join(args[2::2]))
    assert parsed["mcp_servers"]["lexguard"]["env_http_headers"] == {"Cookie": COOKIE_ENV}
    assert parsed["shell_environment_policy"]["exclude"] == [COOKIE_ENV]


def test_published_example_matches_launcher_configuration():
    example = Path("skills/lexguard-support/codex-mcp.example.toml")
    documented = tomllib.loads(example.read_text(encoding="utf-8"))
    args = command("codex", "http://localhost:8000", "http://localhost:5173")
    actual = tomllib.loads("\n".join(args[2::2]))
    assert documented == actual


@pytest.mark.skipif(not shutil.which("codex"), reason="Codex CLI unavailable")
def test_installed_codex_accepts_configuration():
    result = subprocess.run(command(shutil.which("codex"), "http://localhost:8000", "http://localhost:5173") + ["mcp", "get", "lexguard", "--json"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["transport"]["env_http_headers"] == {"Cookie": COOKIE_ENV}


def test_launcher_propagates_session_only_to_child_and_revokes(monkeypatch):
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path.endswith("login"):
            return httpx.Response(200, headers={"set-cookie": "pg_session=synthetic-session; Path=/; HttpOnly"})
        assert request.headers["cookie"] == "pg_session=synthetic-session"
        if request.url.path.endswith("me"):
            return httpx.Response(200, json={"tenant": {"slug": "example"}})
        if request.url.path.endswith("logout"):
            return httpx.Response(204)
        message = json.loads(request.content)
        if message["method"] == "initialize":
            return httpx.Response(200, json={"result": {"protocolVersion": "2025-03-26"}})
        if message["method"] == "notifications/initialized":
            return httpx.Response(202)
        return httpx.Response(200, json={"result": {"tools": []}})

    def launch(args, env, check):
        assert env[COOKIE_ENV] == "pg_session=synthetic-session"
        assert "synthetic-session" not in str(args)
        raise OSError("process could not start")

    monkeypatch.setattr(subprocess, "run", launch)
    with httpx.Client(transport=httpx.MockTransport(handle), base_url="http://localhost", headers={"Origin": "http://localhost"}) as http:
        with pytest.raises(OSError):
            connect(http, "example", "user@example.test", "password", "codex", "http://localhost", "http://localhost")
        assert not list(http.cookies)
    assert calls[-1] == "/api/auth/logout"


def test_bad_login_is_sanitized_and_never_launches():
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(401, text="secret")), base_url="http://localhost") as http:
        with pytest.raises(ConnectionFailure, match="Invalid credentials"):
            connect(http, "example", "user@example.test", "password", "codex", "http://localhost", "http://localhost", probe=True)


async def mcp(http, method="tools/list", params=None):
    return await http.post("/mcp/", headers={"Host": "localhost", "Accept": "application/json, text/event-stream"}, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


async def test_cookie_mcp_expiry_revocation_and_origin(client):  # noqa: F811
    http, app = client
    assert (await mcp(http)).status_code == 401
    await login(http)
    assert (await mcp(http)).status_code == 200
    assert (await http.post("/mcp/", headers={"Origin": "https://untrusted.test"})).status_code == 403
    token = http.cookies.get(COOKIE)
    await http.post("/api/auth/logout")
    http.cookies.set(COOKIE, token)
    assert (await mcp(http)).status_code == 401
    http.cookies.clear()
    await login(http)
    async with app.state.db.sessions.begin() as db:
        sessions = (await db.scalars(select(LoginSession))).all()
        for session in sessions:
            session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert (await mcp(http)).status_code == 401
    http.cookies.clear()
    await login(http)
    async with app.state.db.sessions.begin() as db:
        user = await db.scalar(select(User).where(User.display_name == "Agent"))
        user.active = False
    assert (await mcp(http)).status_code == 401


async def test_mcp_resolves_current_workspace_and_role(client, monkeypatch):  # noqa: F811
    http, app = client
    seen = []

    async def capture(database, secret, user, name, raw):
        seen.append((user.tenant_id, user.roles))
        return {"reference": "fixture", "status": "delivered", "total_paise": 100}

    monkeypatch.setattr("app.tools.mcp.execute", capture)
    identities = []
    for tenant in ("acme", "other"):
        identities.append((await login(http, tenant=tenant)).json()["user"]["id"])
        response = await mcp(http, "tools/call", {"name": "get_order", "arguments": {"reference": "fixture"}})
        assert response.status_code == 200 and not response.json()["result"].get("isError")
    assert seen[0][0] != seen[1][0]
    assert seen[0][1] == ["support_agent"] and seen[1][1] == ["admin"]
    async with app.state.db.sessions.begin() as db:
        user = await db.scalar(select(User).where(User.display_name == "Other Agent"))
        user.roles = []
    await mcp(http, "tools/call", {"name": "get_order", "arguments": {"reference": "fixture"}})
    assert seen[-1][1] == []
    # Restore the real gateway to check that current permissions reject the call.
    monkeypatch.undo()
    denied = await mcp(http, "tools/call", {"name": "get_order", "arguments": {"reference": "fixture"}})
    assert denied.json()["result"]["isError"]


@pytest.mark.skipif(not shutil.which("codex"), reason="Codex CLI unavailable")
async def test_codex_native_mcp_handshake(client, tmp_path):  # noqa: F811
    http, app = client
    await login(http)
    token = http.cookies.get(COOKIE)
    observed = []

    async def record(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        if scope["path"].endswith("/responses"):
            # No model provider is contacted. This test verifies MCP startup only.
            from starlette.responses import JSONResponse
            return await JSONResponse({"error": {"message": "Offline transport check"}}, status_code=400)(scope, receive, send)
        async def wrapped_receive():
            message = await receive()
            if scope["path"] == "/mcp/" and message.get("body"):
                try:
                    observed.append(json.loads(message["body"]).get("method"))
                except ValueError:
                    pass
            return message
        # Transport security recognizes localhost, while the listening port is ephemeral.
        scope = dict(scope, headers=[(k, b"localhost" if k == b"host" else v) for k, v in scope["headers"]])
        await app(scope, wrapped_receive, send)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(record, lifespan="off", log_level="error"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    process = None
    try:
        async with asyncio.timeout(10):
            while not server.started:
                await asyncio.sleep(0.02)
        args = command(shutil.which("codex"), base, "http://testserver")
        for setting in [
            'model_provider="connector_test"', 'model="offline-test"',
            'model_providers.connector_test.name="Offline test"',
            f'model_providers.connector_test.base_url="{base}"',
            'model_providers.connector_test.wire_api="responses"',
            'model_providers.connector_test.requires_openai_auth=false',
            'model_providers.connector_test.request_max_retries=0',
        ]:
            args.extend(["-c", setting])
        args.extend(["exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "-C", str(tmp_path), "--json", "Offline connection test"])
        process = await asyncio.create_subprocess_exec(*args, env={**os.environ, COOKIE_ENV: f"{COOKIE}={token}"}, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=50)
        output = (stdout + stderr).decode(errors="replace")
        assert "initialize" in observed and "tools/list" in observed, output.replace(token, "[redacted]")
        assert token not in output
    finally:
        if process and process.returncode is None:
            process.kill()
            await process.wait()
        server.should_exit = True
        await task
        sock.close()
