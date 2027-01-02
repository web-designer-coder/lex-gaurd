import httpx

from app.connector_doctor import diagnose


def test_healthy_readiness_and_skipped_mcp(capsys):
    def respond(req):
        return httpx.Response(200, json={"status": "live" if req.url.path.endswith("live") else "ready"})
    with httpx.Client(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        assert diagnose(client) == 0
    output = capsys.readouterr().out
    assert "PASS API process" in output
    assert "PASS Dependency readiness" in output
    assert "SKIP Authenticated MCP" in output


def test_unavailable_service_does_not_leak_response(capsys):
    def respond(req):
        if req.url.path.endswith("live"):
            return httpx.Response(200, json={"status": "live"})
        return httpx.Response(503, text="sensitive-database-details")
    with httpx.Client(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        assert diagnose(client) == 1
    output = capsys.readouterr().out
    assert "FAIL Dependency readiness" in output
    assert "sensitive-database-details" not in output


def test_mcp_authentication_failure_is_reported(capsys):
    def respond(req):
        if req.url.path.endswith("login"):
            return httpx.Response(401, text="sensitive-password")
        return httpx.Response(200, json={"status": "live" if req.url.path.endswith("live") else "ready"})
    with httpx.Client(transport=httpx.MockTransport(respond), base_url="http://localhost") as client:
        assert diagnose(client, "acme", "user@example.test", "secret") == 1
    output = capsys.readouterr().out
    assert "FAIL Authenticated MCP - Invalid credentials or expired session" in output
    assert "sensitive-password" not in output and "secret" not in output


def test_authenticated_check_discovers_tools_and_revokes(capsys):
    calls = []

    def respond(req):
        import json

        calls.append(req.url.path)
        if req.url.path.endswith("login"):
            return httpx.Response(200, headers={"set-cookie": "pg_session=test-session; Path=/"})
        if req.url.path.endswith("logout"):
            return httpx.Response(204)
        if req.url.path.endswith("me"):
            return httpx.Response(200, json={"tenant": {"slug": "acme"}})
        if req.url.path == "/mcp/":
            assert req.headers["cookie"] == "pg_session=test-session"
            method = json.loads(req.content)["method"]
            if method == "initialize":
                return httpx.Response(200, json={"result": {"protocolVersion": "2025-03-26"}})
            if method == "notifications/initialized":
                return httpx.Response(202)
            return httpx.Response(200, json={"result": {"tools": []}})
        return httpx.Response(200, json={"status": "live" if req.url.path.endswith("live") else "ready"})

    with httpx.Client(transport=httpx.MockTransport(respond), base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
        assert diagnose(client, "acme", "user@example.test", "password") == 0
    assert calls[-1] == "/api/auth/logout"
    assert "test-session" not in capsys.readouterr().out
