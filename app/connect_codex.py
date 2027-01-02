"""Launch Codex with an ephemeral authenticated LexGuard MCP connection."""

import argparse
import getpass
import ipaddress
import json
import os
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

import httpx

COOKIE = "pg_session"
COOKIE_ENV = "LEXGUARD_SESSION_COOKIE"


class ConnectionFailure(Exception):
    pass


def origin_url(value: str) -> str:
    url = urlsplit(value)
    try:
        port = url.port
        local = url.hostname == "localhost" or ipaddress.ip_address(url.hostname or "").is_loopback
    except ValueError:
        local = url.hostname == "localhost"
        try:
            port = url.port
        except ValueError as exc:
            raise argparse.ArgumentTypeError("Invalid port") from exc
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username
            or url.password or url.path not in {"", "/"} or url.query or url.fragment
            or (url.scheme == "http" and not local) or port == 0):
        raise argparse.ArgumentTypeError("Use an HTTPS origin, or HTTP on loopback, without a path")
    return value.rstrip("/")


def checked(response):
    if response.status_code >= 300:
        messages = {
            401: "Invalid credentials or expired session. Sign in again.",
            403: "Access denied. Check the trusted origin and account permissions.",
            421: "The MCP host was rejected. Check the API URL and MCP_ALLOWED_HOSTS.",
            429: "Too many login attempts. Wait before signing in again.",
            503: "LexGuard is temporarily unavailable. Check service readiness and try again.",
        }
        raise ConnectionFailure(messages.get(response.status_code, f"Service returned HTTP {response.status_code}."))
    return response


def command(executable: str, base: str, origin: str) -> list[str]:
    server = "mcp_servers.lexguard"
    settings = {
        server: {
            "url": base + "/mcp/",
            "env_http_headers": {"Cookie": COOKIE_ENV},
            "http_headers": {"Origin": origin},
            "required": True, "enabled": True,
        },
        "shell_environment_policy.exclude": [COOKIE_ENV],
    }
    def toml(value):
        if isinstance(value, dict):
            return "{ " + ", ".join(f"{json.dumps(k)} = {toml(v)}" for k, v in value.items()) + " }"
        return json.dumps(value)

    result = [executable]
    for key, value in settings.items():
        # JSON strings and arrays are TOML-compatible; maps need TOML inline table syntax.
        result.extend(["-c", f"{key}={toml(value)}"])
    return result


def connect(client, tenant, email, password, executable, base, origin, *, probe=False):
    logged_in = False
    try:
        checked(client.post("/api/auth/login", json={
            "tenant": tenant, "email": email, "password": password,
        }))
        password = ""
        logged_in = True
        token = client.cookies.get(COOKIE)
        if not token:
            raise ConnectionFailure("Login returned no session cookie.")
        me = checked(client.get("/api/auth/me")).json()
        if me["tenant"]["slug"] != tenant:
            raise ConnectionFailure("The authenticated workspace does not match the request.")
        headers = {"Accept": "application/json, text/event-stream"}
        initialized = checked(client.post("/mcp/", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "lexguard-connection-check", "version": "0.1.0"}},
        })).json()
        if "result" not in initialized:
            raise ConnectionFailure("MCP initialization failed.")
        headers["MCP-Protocol-Version"] = initialized["result"]["protocolVersion"]
        checked(client.post("/mcp/", headers=headers, json={
            "jsonrpc": "2.0", "method": "notifications/initialized",
        }))
        catalog = checked(client.post("/mcp/", headers=headers, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/list",
        })).json()
        if "tools" not in catalog.get("result", {}):
            raise ConnectionFailure("MCP tool discovery failed.")
        print("Workspace authenticated. MCP initialization and tool discovery passed.")
        print("Session expires according to the server policy. Rerun this launcher to reconnect.")
        if probe:
            return 0
        environment = os.environ.copy()
        environment[COOKIE_ENV] = f"{COOKIE}={token}"
        try:
            return subprocess.run(command(executable, base, origin), env=environment, check=False).returncode
        finally:
            environment.pop(COOKIE_ENV, None)
    finally:
        if logged_in:
            try:
                checked(client.post("/api/auth/logout"))
                print("LexGuard session revoked.")
            except (httpx.HTTPError, ConnectionFailure):
                print("Could not confirm logout. The session remains valid until revoked or expired.", file=sys.stderr)
                if probe:
                    raise ConnectionFailure("Could not confirm session revocation.") from None
            client.cookies.clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=origin_url, default="http://localhost:8000")
    parser.add_argument("--origin", type=origin_url, default="http://localhost:5173",
                        help="Frontend origin allowed by PUBLIC_ORIGINS")
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--check", action="store_true", help="Check login and MCP, then revoke without launching a model")
    args = parser.parse_args()
    executable = shutil.which("codex")
    if not args.check and not executable:
        parser.error("Install Codex CLI before launching, or use --check to verify the server.")
    try:
        with httpx.Client(base_url=args.base, headers={"Origin": args.origin},
                          timeout=30, follow_redirects=False) as client:
            return connect(client, args.tenant, args.email, getpass.getpass("LexGuard password: "), executable,
                           args.base, args.origin, probe=args.check)
    except (ConnectionFailure, httpx.HTTPError, ValueError, OSError) as exc:
        # Network exception strings may include headers. Only known application errors are shown.
        print(str(exc) if isinstance(exc, ConnectionFailure) else "Connection failed. Check the endpoint and service status.", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
