import asyncio
import logging
import time
from contextlib import asynccontextmanager, nullcontext
from uuid import UUID, uuid4

import jwt
from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, RedirectResponse

from app.auth import (
    COOKIE,
    authenticate,
    create_session,
    current_user,
    get_db,
    password_hasher,
    settings_for,
    throttle_login,
)
from app.config import Settings, get_settings
from app.contracts import CreateWorkspaceRequest, LoginRequest, Principal, TenantOption, Workspace
from app.db import Database, IdentityLink, LoginSession, Tenant, User
from app.diagnostics import configure_diagnostics
from app.knowledge.inference import Inference
from app.knowledge.jobs import run_worker
from app.knowledge.router import router as knowledge_router
from app.model_budget import ModelBudget
from app.model_gateway import LiteLLMProvider, ModelGateway
from app.model_metrics import ModelMetrics
from app.operations import router as operations_router
from app.shopify.client import ShopifyClient
from app.shopify.router import router as shopify_router
from app.telemetry import Telemetry, request_span
from app.tools.approval_router import router as approval_router
from app.tools.mcp import AuthenticatedTransport, build_mcp
from app.tools.router import router as tools_router
from app.workspace_admin import router as workspace_admin_router

logger = logging.getLogger("policyguard.requests")


async def prune_model_metrics(metrics):
    while True:
        try:
            await metrics.prune()
        except SQLAlchemyError:
            logger.warning("Model metrics retention job unavailable")
        await asyncio.sleep(3600)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    mcp = build_mcp(settings)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        provider = LiteLLMProvider(settings) if settings.hosted_routes else None
        # LiteLLM registers its own logger handlers during import.
        configure_diagnostics()
        app.state.db = Database(settings.database_url)
        app.state.inference = Inference(settings)
        app.state.shopify_client = ShopifyClient(settings)
        app.state.redis = Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2
        )
        app.state.jwks = (
            jwt.PyJWKClient(settings.oidc_jwks_url, timeout=5) if settings.oidc_jwks_url else None
        )
        app.state.telemetry = Telemetry(settings)
        app.state.model_budget = ModelBudget(app.state.db, settings.model_monthly_budget_microusd)
        app.state.model_metrics = ModelMetrics(app.state.db)
        retention_task = asyncio.create_task(prune_model_metrics(app.state.model_metrics))
        ingestion_task = (
            asyncio.create_task(run_worker(app.state.db, app.state.inference))
            if app.state.db.engine.dialect.name == "postgresql" else None
        )
        try:
            app.state.model_gateway = ModelGateway(
                settings, app.state.redis, app.state.model_budget, app.state.telemetry, provider,
                app.state.model_metrics,
            ) if provider else None
            async with mcp.session_manager.run():
                yield
        finally:
            retention_task.cancel()
            await asyncio.gather(retention_task, return_exceptions=True)
            if ingestion_task:
                ingestion_task.cancel()
                await asyncio.gather(ingestion_task, return_exceptions=True)
            await asyncio.to_thread(app.state.telemetry.close)
            await app.state.redis.aclose()
            await app.state.db.engine.dispose()

    app = FastAPI(title="LexGuard", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(knowledge_router)
    app.include_router(tools_router)
    app.include_router(approval_router)
    app.include_router(operations_router)
    app.include_router(shopify_router)
    app.include_router(workspace_admin_router)
    app.mount("/mcp", AuthenticatedTransport(mcp_app, app))
    oauth = OAuth()
    if settings.oidc_client_id:
        app.add_middleware(
            SessionMiddleware,
            secret_key=settings.jwt_secret,
            session_cookie="pg_oidc_flow",
            max_age=600,
            same_site="lax",
            https_only=settings.cookie_secure,
            path="/api/auth/sso",
        )
        oauth.register(
            name="identity",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            server_metadata_url=settings.oidc_issuer.rstrip("/")
            + "/.well-known/openid-configuration",
            client_kwargs={"scope": "openid", "code_challenge_method": "S256"},
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # Validation errors can echo original input, including credentials.
        return JSONResponse({"detail": "Invalid request data"}, status_code=422)

    @app.middleware("http")
    async def request_boundary(request: Request, call_next):
        request_id = str(uuid4())
        start = time.perf_counter()
        # Browser mutations must originate from an explicitly trusted UI.
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin", "").rstrip("/")
            if origin and origin not in settings.origins:
                return Response("Untrusted origin", status_code=403)
            if not origin and (
                request.cookies.get(COOKIE) or request.url.path in {
                    "/api/auth/login", "/api/auth/register", "/api/workspace/accept-invitation",
                }
            ):
                return Response("Origin required", status_code=403)
        telemetry = getattr(request.app.state, "telemetry", None)
        with telemetry.request(request) if telemetry else nullcontext({}) as fields:
            try:
                response = await call_next(request)
            except Exception:
                # Driver and SDK exception text can contain raw inputs.
                response = JSONResponse({"detail": "Internal server error"}, status_code=500)
            fields["http.response.status_code"] = response.status_code
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        logger.info(
            "request id=%s route=%s status=%s duration_ms=%.1f",
            request_id,
            route,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

    @app.get("/health/live")
    async def live():
        return {"status": "live"}

    @app.get("/health/ready")
    async def ready(request: Request):
        try:
            async with request.app.state.db.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                await conn.execute(text("SELECT 1 FROM alembic_version LIMIT 1"))
            await request.app.state.redis.ping()
        except Exception as exc:
            raise HTTPException(503, "Dependencies unavailable") from exc
        return {"status": "ready"}

    async def workspace(db: AsyncSession, user: User) -> Workspace:
        tenant = await db.get(Tenant, user.tenant_id)
        if not tenant:
            raise HTTPException(403, "Workspace unavailable")
        return Workspace(
            user=Principal.model_validate(user), tenant=TenantOption.model_validate(tenant)
        )

    @app.post("/api/auth/register", response_model=Workspace, status_code=201)
    async def register(
        body: CreateWorkspaceRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)
    ):
        await throttle_login(request, body.tenant, body.email)
        tenant = Tenant(name=body.company_name, slug=body.tenant)
        db.add(tenant)
        try:
            await db.flush()
        except IntegrityError as exc:
            await db.rollback()
            if await db.scalar(select(Tenant.id).where(Tenant.slug == body.tenant)):
                raise HTTPException(409, "That workspace code is already in use. Choose another.") from exc
            raise
        user = User(tenant_id=tenant.id, email=body.email, display_name=body.display_name,
                    password_hash=await asyncio.to_thread(password_hasher.hash, body.password),
                    roles=["admin"], groups=[])
        db.add(user)
        await db.flush()
        await create_session(db, user, response, settings_for(request))
        return await workspace(db, user)

    @app.post("/api/auth/login", response_model=Workspace)
    async def login(
        body: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)
    ):
        with request_span(request, "auth.login"):
            await throttle_login(request, body.tenant, body.email)
            user = await authenticate(db, body.tenant, body.email, body.password)
            await create_session(db, user, response, settings_for(request))
        return await workspace(db, user)

    @app.get("/api/models/usage")
    async def model_usage(request: Request, user: User = Depends(current_user)):
        if "admin" not in user.roles:
            raise HTTPException(403, "Administrator access required")
        return await request.app.state.model_budget.usage(user.tenant_id)

    @app.get("/api/models/metrics")
    async def model_metrics(request: Request, user: User = Depends(current_user)):
        if "admin" not in user.roles:
            raise HTTPException(403, "Administrator access required")
        return await request.app.state.model_metrics.summary(user.tenant_id)

    @app.get("/api/models/config")
    async def model_config(user: User = Depends(current_user)):
        if "admin" not in user.roles:
            raise HTTPException(403, "Administrator access required")
        return {
            "mode": settings.answer_mode, "hosted_enabled": bool(settings.hosted_routes),
            "routes": settings.hosted_routes, "timeout_seconds": settings.model_timeout_seconds,
            "cache_ttl_seconds": settings.model_cache_ttl_seconds,
            "output_tokens": settings.model_output_tokens,
        }

    @app.get("/api/auth/me", response_model=Workspace)
    async def me(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
        return await workspace(db, user)

    @app.get("/api/auth/config")
    async def auth_config():
        return {"sso_enabled": bool(settings.oidc_client_id)}

    @app.get("/api/auth/sso/start")
    async def sso_start(request: Request):
        if not settings.oidc_client_id:
            raise HTTPException(404, "SSO is not configured")
        return await oauth.identity.authorize_redirect(request, settings.oidc_redirect_uri)

    @app.get("/api/auth/sso/callback")
    async def sso_callback(request: Request, db: AsyncSession = Depends(get_db)):
        if not settings.oidc_client_id:
            raise HTTPException(404, "SSO is not configured")
        try:
            token = await oauth.identity.authorize_access_token(request)
            claims = token.get("userinfo")
            if not claims or claims.get("iss") != settings.oidc_issuer or not claims.get("sub"):
                raise ValueError("Invalid identity claims")
        except (OAuthError, ValueError) as exc:
            raise HTTPException(401, "SSO sign-in failed") from exc
        user = await db.scalar(
            select(User)
            .join(IdentityLink, IdentityLink.user_id == User.id)
            .where(
                IdentityLink.issuer == claims["iss"],
                IdentityLink.subject == claims["sub"],
                User.active.is_(True),
            )
        )
        if not user:
            raise HTTPException(403, "This identity has no provisioned workspace")
        response = RedirectResponse(settings.origins[0] + "/workspace", status_code=303)
        await create_session(db, user, response, settings)
        return response

    @app.post("/api/auth/logout", status_code=204)
    async def logout(
        request: Request,
        response: Response,
        user: User = Depends(current_user),
        db: AsyncSession = Depends(get_db),
    ):
        if request.headers.get("authorization") or not request.cookies.get(COOKIE):
            raise HTTPException(400, "Use your identity provider to end external sessions")
        from sqlalchemy import update

        from app.auth import AUDIENCE, ISSUER

        claims = jwt.decode(
            request.cookies[COOKIE],
            settings.jwt_secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
        )
        await db.execute(
            update(LoginSession)
            .where(LoginSession.user_id == user.id, LoginSession.id == UUID(claims["sid"]))
            .values(revoked=True)
        )
        await db.commit()
        response.delete_cookie(
            COOKIE, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict"
        )
        response.status_code = 204
        return response

    return app
