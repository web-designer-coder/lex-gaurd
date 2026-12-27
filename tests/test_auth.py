import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.auth import AUDIENCE, COOKIE, ISSUER, password_hasher
from app.config import Settings
from app.db import Base, IdentityLink, Tenant, User, WorkspaceInvitation
from app.main import create_app


async def test_model_config_is_admin_only_and_contains_no_keys(client):
    http, _ = client
    await http.post("/api/auth/login", json={
        "tenant": "acme", "email": "agent@example.test", "password": "correct-password",
    })
    assert (await http.get("/api/models/config")).status_code == 403
    await http.post("/api/auth/login", json={
        "tenant": "other", "email": "agent@example.test", "password": "correct-password",
    })
    response = await http.get("/api/models/config")
    assert response.status_code == 200
    assert response.json()["routes"] == []
    assert not response.json()["hosted_enabled"]
    assert "key" not in response.text.lower()


async def test_shopify_no_connection_is_explicit_and_import_requires_auth(client):
    http, _ = client
    assert (await http.post("/api/integrations/shopify/orders/import", json={"order_id": "101"})).status_code == 401
    await http.post("/api/auth/login", json={
        "tenant": "acme", "email": "agent@example.test", "password": "correct-password",
    })
    assert (await http.get("/api/integrations/shopify/status")).json() == {"configured": False}
    assert (await http.post("/api/integrations/shopify/orders/import", json={"order_id": "101"})).status_code == 404


async def test_refund_policy_publish_is_workspace_scoped_and_version_checked(client):
    http, _ = client
    base = "/api/workspace/refund-policy"
    proposal = {"expected_version": 1, "automatic_limit_paise": 200000, "change_note": "New cutoff"}
    assert (await http.get(base)).status_code == 401
    await login(http)
    assert (await http.get(base)).json()["version"] == 1
    assert (await http.post(base, json=proposal)).status_code == 403
    await login(http, tenant="other")
    created = await http.post(base, json=proposal)
    assert created.status_code == 201 and created.json()["version"] == 2
    assert (await http.post(base, json=proposal)).status_code == 409
    history = (await http.get(base + "/history")).json()["versions"]
    assert [item["version"] for item in history] == [2, 1]
    await login(http)
    assert (await http.get(base)).json()["automatic_limit_paise"] == 100000
    assert (await http.get(base + "/history")).status_code == 403


async def test_workspace_invitation_role_changes_and_session_revocation(client):
    http, app = client
    base = "/api/workspace"
    assert (await http.get(f"{base}/members")).status_code == 401
    foreign = (await login(http)).json()["user"]["id"]
    assert (await http.get(f"{base}/members")).status_code == 403
    assert (await http.get(f"{base}/documents")).status_code == 403
    admin = (await login(http, tenant="other")).json()["user"]["id"]
    update_access = {"active": True, "roles": ["billing_lead"], "groups": ["billing"]}
    assert (await http.post(f"{base}/members/{foreign}", json=update_access)).status_code == 404
    assert (await http.post(f"{base}/members/{admin}", json=update_access)).status_code == 409
    payload = {"email": " Reviewer@example.test ", "roles": ["support_agent"], "groups": []}
    first = await http.post(f"{base}/invitations", json=payload)
    assert first.status_code == 201
    assert first.headers["cache-control"] == "no-store"
    second = await http.post(f"{base}/invitations", json=payload)
    assert second.status_code == 201
    invited = second.json()
    assert invited["email"] == "reviewer@example.test"
    listing = (await http.get(f"{base}/invitations")).json()["invitations"]
    assert len(listing) == 1 and listing[0]["id"] == invited["id"]
    assert "token" not in listing[0] and "token_hash" not in listing[0]
    async with app.state.db.sessions() as db:
        stored = (await db.scalars(select(WorkspaceInvitation))).all()
        assert all(len(row.token_hash) == 64 and row.token_hash != invited["token"] for row in stored)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as recipient:
        accept = {"display_name": "Test Reviewer", "password": "workspace-test-password"}
        assert (await recipient.post(
            f"{base}/accept-invitation", json=accept | {"token": first.json()["token"]},
        )).status_code == 404
        accepted = await recipient.post(
            f"{base}/accept-invitation", json=accept | {"token": invited["token"]},
        )
        assert accepted.status_code == 201 and accepted.json() == {
            "tenant": "other", "email": invited["email"],
        }
        assert (await recipient.post(
            f"{base}/accept-invitation", json=accept | {"token": invited["token"]},
        )).status_code == 404
        result = await login(recipient, tenant="other", email=invited["email"], password=accept["password"])
        assert result.status_code == 200
        member = result.json()["user"]["id"]
        assert (await recipient.get("/api/approvals")).json()["can_review"] is False
        assert (await http.post(f"{base}/members/{member}", json=update_access)).status_code == 200
        assert (await recipient.get("/api/approvals")).json()["can_review"] is True
        assert (await http.post(
            f"{base}/members/{member}", json=update_access | {"active": False},
        )).status_code == 200
        assert (await recipient.get("/api/auth/me")).status_code == 401
        assert (await http.post(f"{base}/members/{member}", json=update_access)).status_code == 200
        assert (await recipient.get("/api/auth/me")).status_code == 401


async def test_stream_requires_auth_and_sends_terminal_errors(client, monkeypatch):
    http, _ = client
    assert (await http.post("/api/knowledge/query/stream", json={"question": "Returns?"})).status_code == 401
    await http.post("/api/auth/login", json={
        "tenant": "acme", "email": "agent@example.test", "password": "correct-password",
    })

    async def broken(*args):
        yield {"type": "stage", "stage": "retrieving"}
        raise RuntimeError("sensitive-provider-detail")

    monkeypatch.setattr("app.knowledge.router.query_events", broken)
    response = await http.post("/api/knowledge/query/stream", json={"question": "Returns?"})
    assert response.status_code == 200
    assert response.headers["x-accel-buffering"] == "no"
    import json
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [event["type"] for event in events] == ["stage", "error"]
    assert "sensitive-provider-detail" not in response.text


class TestRedis:
    __test__ = False

    def __init__(self):
        self.counts = defaultdict(int)

    async def eval(self, script, number, key, ttl):
        self.counts[key] += 1
        return self.counts[key]

    async def ping(self):
        return True

    async def aclose(self):
        pass

    def pipeline(self, transaction=True):
        return TestPipeline()


class TestPipeline:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def lpush(self, *args):
        return self

    def ltrim(self, *args):
        return self

    def expire(self, *args):
        return self

    async def execute(self):
        return []


@asynccontextmanager
async def app_lifespan(app):
    # AnyIO task groups must exit in the same task that entered them.
    ready, stop = asyncio.Event(), asyncio.Event()

    async def run():
        async with app.router.lifespan_context(app):
            ready.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await ready.wait()
    try:
        yield
    finally:
        stop.set()
        await task


@pytest.fixture(scope="module")
def password_hash():
    return password_hasher.hash("correct-password")


@pytest.fixture
async def client(tmp_path, password_hash):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        jwt_secret="test-secret-" * 4,
        public_origins="http://testserver",
    )
    app = create_app(settings)
    async with app_lifespan(app):
        await app.state.redis.aclose()
        app.state.redis = TestRedis()
        async with app.state.db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with app.state.db.sessions() as session:
            a = Tenant(slug="acme", name="Acme")
            b = Tenant(slug="other", name="Other")
            session.add_all([a, b])
            await session.flush()
            session.add_all(
                [
                    User(
                        tenant_id=a.id,
                        email="agent@example.test",
                        display_name="Agent",
                        password_hash=password_hash,
                        roles=["support_agent"],
                        groups=["support"],
                    ),
                    User(
                        tenant_id=b.id,
                        email="agent@example.test",
                        display_name="Other Agent",
                        password_hash=password_hash,
                        roles=["admin"],
                        groups=[],
                    ),
                    User(
                        tenant_id=a.id,
                        email="disabled@example.test",
                        display_name="Disabled",
                        password_hash=password_hash,
                        roles=[],
                        groups=[],
                        active=False,
                    ),
                ]
            )
            await session.commit()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Origin": "http://testserver"},
        ) as http:
            yield http, app


async def login(http, tenant="acme", email="agent@example.test", password="correct-password"):
    return await http.post(
        "/api/auth/login", json={"tenant": tenant, "email": email, "password": password}
    )


async def test_self_service_workspace_creation(client):
    http, _ = client
    body = dict(tenant="orbit-test", company_name="Orbit Supply", display_name="First Admin",
                email="Owner@example.test", password="example-new-password")
    created = await http.post("/api/auth/register", json=body)
    assert created.status_code == 201
    workspace = created.json()
    assert workspace["tenant"]["name"] == "Orbit Supply"
    assert workspace["user"]["roles"] == ["admin"]
    assert (await http.get("/api/auth/me")).json() == workspace
    assert (await http.post("/api/auth/logout")).is_success
    assert (await http.post("/api/auth/register", json={**body, "email": "different@example.test"})).status_code == 409
    assert (await http.get("/api/auth/me")).status_code == 401
    assert (await login(http, body["tenant"], body["email"], body["password"])).json() == workspace


async def test_login_session_and_logout(client):
    http, _ = client
    assert (await http.get("/api/auth/me")).status_code == 401
    response = await login(http)
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    assert response.json()["tenant"]["slug"] == "acme"
    assert response.json()["user"]["roles"] == ["support_agent"]
    token = http.cookies.get(COOKIE)
    assert (await http.get("/api/auth/me")).status_code == 200
    assert (await http.post("/api/auth/logout")).status_code == 204
    http.cookies.set(COOKIE, token)
    assert (await http.get("/api/auth/me")).status_code == 401


async def test_workspace_is_resolved_from_credentials(client):
    http, _ = client
    a = (await login(http)).json()
    b = (await login(http, tenant="other")).json()
    assert a["user"]["id"] != b["user"]["id"]
    assert a["tenant"]["id"] != b["tenant"]["id"]
    assert (await http.get("/api/auth/me")).json()["user"]["roles"] == ["admin"]
    assert (await login(http, tenant="missing")).status_code == 401
    assert (await login(http, email="disabled@example.test")).status_code == 401
    assert (await login(http, password="wrong")).status_code == 401


async def test_origin_and_rate_limits(client):
    http, _ = client
    payload = {"tenant": "acme", "email": "agent@example.test", "password": "wrong"}
    assert (
        await http.post(
            "/api/auth/login", json=payload, headers={"Origin": "https://untrusted.test"}
        )
    ).status_code == 403
    for _ in range(10):
        assert (await http.post("/api/auth/login", json=payload)).status_code == 401
    assert (await http.post("/api/auth/login", json=payload)).status_code == 429


async def test_expired_and_forged_tokens_rejected(client):
    http, app = client
    await login(http)
    original = http.cookies.get(COOKIE)
    claims = jwt.decode(
        original,
        app.state.settings.jwt_secret,
        algorithms=["HS256"],
        audience=AUDIENCE,
        issuer=ISSUER,
    )
    claims["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    expired = jwt.encode(claims, app.state.settings.jwt_secret, algorithm="HS256")
    http.cookies.clear()
    http.cookies.set(COOKIE, expired)
    assert (await http.get("/api/auth/me")).status_code == 401
    http.cookies.clear()
    http.cookies.set(COOKIE, jwt.encode(claims, "wrong-secret" * 4, algorithm="HS256"))
    assert (await http.get("/api/auth/me")).status_code == 401


async def test_sso_disabled_without_configuration(client):
    http, _ = client
    assert (await http.get("/api/auth/config")).json() == {"sso_enabled": False}
    assert (await http.get("/api/auth/sso/start")).status_code == 404
    assert (
        await http.get("/api/auth/me", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401


async def test_knowledge_ingestion_requires_admin(client):
    http, _ = client
    await login(http)
    response = await http.post(
        "/api/knowledge/documents",
        json={
            "external_key": "policy",
            "title": "Policy",
            "version": 1,
            "tenant_wide": True,
            "content": "A policy document.",
        },
    )
    assert response.status_code == 403


async def test_external_bearer_requires_linked_identity_and_valid_claims(client):
    http, app = client
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = "https://identity.example.test"
    app.state.settings.oidc_issuer = issuer
    app.state.settings.oidc_audience = "policyguard-api"
    app.state.settings.oidc_jwks_url = issuer + "/keys"

    class LocalKeys:
        def get_signing_key_from_jwt(self, token):
            return type("SigningKey", (), {"key": key.public_key()})()

    app.state.jwks = LocalKeys()
    async with app.state.db.sessions() as session:
        user = await session.scalar(select(User).where(User.display_name == "Agent"))
        session.add(IdentityLink(issuer=issuer, subject="subject-1", user_id=user.id))
        await session.commit()

    def token(subject="subject-1", audience="policyguard-api"):
        return jwt.encode(
            {
                "iss": issuer,
                "sub": subject,
                "aud": audience,
                "exp": datetime.now(UTC) + timedelta(minutes=5),
            },
            key,
            algorithm="RS256",
        )

    async def me(bearer):
        return await http.get("/api/auth/me", headers={"Authorization": f"Bearer {bearer}"})

    response = await me(token())
    assert response.status_code == 200
    assert response.json()["tenant"]["slug"] == "acme"
    assert (await me(token(subject="unlinked"))).status_code == 401
    assert (await me(token(audience="other-api"))).status_code == 401


def test_production_requires_secure_cookie():
    with pytest.raises(ValueError, match="secure cookies"):
        Settings(app_env="production", database_url="sqlite+aiosqlite://", jwt_secret="x" * 32)
