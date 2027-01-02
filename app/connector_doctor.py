"""Check LexGuard availability and optionally verify an MCP account."""

import argparse
import getpass
import shutil
import sys

import httpx

from app.connect_codex import ConnectionFailure, connect, origin_url


def diagnose(client, tenant=None, email=None, password=None):
    """Return a nonzero result for required checks that cannot be verified."""
    failed = False
    for label, path, expected in (
        ("API process", "/health/live", "live"),
        ("Dependency readiness", "/health/ready", "ready"),
    ):
        try:
            response = client.get(path)
            if response.status_code != 200 or response.json().get("status") != expected:
                raise ValueError("unexpected health response")
            print(f"PASS {label}")
        except (httpx.HTTPError, ValueError, AttributeError):
            failed = True
            if path.endswith("ready"):
                print("FAIL Dependency readiness - check PostgreSQL, the migration table and Redis. Run migrations and check service logs.")
            else:
                print("FAIL API process - check the API URL, TLS, port and whether the service is running.")
    print("INFO Readiness checks database connectivity, presence of the Alembic version table and Redis. It does not verify migration revision or each dependency separately.")
    if not shutil.which("codex"):
        print("WARN Codex CLI was not found on PATH. Install it to launch the agent.")
    else:
        print("PASS Codex CLI found")
    if tenant and email and password is not None:
        try:
            connect(client, tenant, email, password, None, str(client.base_url).rstrip("/"),
                    client.headers.get("Origin", ""), probe=True)
        except ConnectionFailure as exc:
            failed = True
            print(f"FAIL Authenticated MCP - {exc}")
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            failed = True
            print("FAIL Authenticated MCP - check credentials, workspace, trusted origin, MCP host and server logs.")
    else:
        print("SKIP Authenticated MCP - supply --tenant and --email to test login and tool discovery.")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=origin_url, default="http://localhost:8000")
    parser.add_argument("--origin", type=origin_url, default="http://localhost:5173")
    parser.add_argument("--tenant")
    parser.add_argument("--email")
    args = parser.parse_args()
    if bool(args.tenant) != bool(args.email):
        parser.error("Provide both --tenant and --email, or neither.")
    try:
        password = getpass.getpass("LexGuard password: ") if args.tenant else None
        with httpx.Client(base_url=args.base, headers={"Origin": args.origin}, timeout=10,
                          follow_redirects=False) as client:
            return diagnose(client, args.tenant, args.email, password)
    except (KeyboardInterrupt, EOFError):
        print("\nDiagnostics cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
