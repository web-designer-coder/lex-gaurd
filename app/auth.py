import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import IdentityLink, LoginSession, Tenant, User

COOKIE = "pg_session"
ISSUER = "policyguard-ops"
AUDIENCE = "policyguard-workspace"
password_hasher = PasswordHasher()
dummy_hash = password_hasher.hash(secrets.token_urlsafe(32))


def unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid or expired session")


def verify_password(value: str, encoded: str) -> bool:
    try:
        return password_hasher.verify(encoded, value)
    except (VerificationError, InvalidHashError):
        return False


async def get_db(request: Request):
    async with request.app.state.db.sessions() as session:
        yield session


def settings_for(request: Request) -> Settings:
    return request.app.state.settings


async def throttle_login(request: Request, tenant: str, email: str) -> None:
    # Atomic counters expire even if a worker dies between requests.
    client = request.client.host if request.client else "unknown"
    keys = [f"login:ip:{client}", f"login:account:{tenant}:{email.lower()}"]
    script = """
    local n = redis.call('INCR', KEYS[1])
    if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
    return n
    """
    try:
        for key, limit in zip(keys, (40, 10), strict=True):
            digest = hashlib.sha256(key.encode()).hexdigest()
            count = await request.app.state.redis.eval(script, 1, f"pg:{digest}", 60)
            if count > limit:
                raise HTTPException(429, "Too many login attempts", headers={"Retry-After": "60"})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Login service temporarily unavailable") from exc


async def authenticate(db: AsyncSession, tenant: str, email: str, password: str) -> User:
    user = await db.scalar(
        select(User).join(Tenant).where(Tenant.slug == tenant, User.email == email.strip().lower())
    )
    valid = await asyncio.to_thread(
        verify_password, password, (user and user.password_hash) or dummy_hash
    )
    if not user or not user.active or not user.password_hash or not valid:
        raise HTTPException(401, "Invalid workspace or credentials")
    return user


async def create_session(db: AsyncSession, user: User, response: Response, settings: Settings):
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.session_minutes)
    session = LoginSession(user_id=user.id, expires_at=expires)
    db.add(session)
    await db.flush()
    token = jwt.encode(
        {
            "sub": str(user.id),
            "sid": str(session.id),
            "iat": now,
            "exp": expires,
            "iss": ISSUER,
            "aud": AUDIENCE,
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    await db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


async def external_user(token: str, db: AsyncSession, request: Request) -> User:
    settings = settings_for(request)
    if not settings.oidc_jwks_url:
        raise unauthorized()
    try:

        def decode():
            key = request.app.state.jwks.get_signing_key_from_jwt(token).key
            return jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=settings.oidc_issuer,
                audience=settings.oidc_audience,
                options={"require": ["exp", "sub", "iss", "aud"]},
            )

        claims = await asyncio.to_thread(decode)
        user = await db.scalar(
            select(User)
            .join(IdentityLink, IdentityLink.user_id == User.id)
            .where(IdentityLink.issuer == claims["iss"], IdentityLink.subject == claims["sub"])
        )
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise unauthorized() from exc
    if not user or not user.active:
        raise unauthorized()
    return user


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    from app.telemetry import request_span

    with request_span(request, "auth.resolve"):
        return await resolve_user(request, db)


async def resolve_user(request: Request, db: AsyncSession) -> User:
    authorization = request.headers.get("authorization", "")
    if authorization:
        if not authorization.startswith("Bearer "):
            raise unauthorized()
        return await external_user(authorization[7:], db, request)
    token = request.cookies.get(COOKIE)
    if not token:
        raise unauthorized()
    try:
        claims = jwt.decode(
            token,
            settings_for(request).jwt_secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "sid", "exp", "iss", "aud"]},
        )
        user_id, session_id = UUID(claims["sub"]), UUID(claims["sid"])
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise unauthorized() from exc
    user = await db.scalar(
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.active.is_(True),
            LoginSession.id == session_id,
            LoginSession.revoked.is_(False),
            LoginSession.expires_at > datetime.now(UTC),
        )
    )
    if not user:
        raise unauthorized()
    return user
