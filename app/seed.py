"""Explicit development seed. Never run in production."""

import asyncio
import json
from pathlib import Path

from sqlalchemy import select

from app.auth import password_hasher
from app.config import get_settings
from app.db import Database, Tenant, User


async def main():
    settings = get_settings()
    if settings.app_env != "development":
        raise SystemExit("Development seeding is disabled outside development")
    accounts = json.loads(Path(".local/credentials.json").read_text(encoding="utf-8"))
    db = Database(settings.database_url)
    try:
        async with db.sessions() as session:
            for account in accounts:
                tenant = await session.scalar(
                    select(Tenant).where(Tenant.slug == account["tenant"])
                )
                if not tenant:
                    tenant = Tenant(slug=account["tenant"], name=account["tenant"].title())
                    session.add(tenant)
                    await session.flush()
                user = await session.scalar(
                    select(User).where(
                        User.tenant_id == tenant.id, User.email == account["email"].lower()
                    )
                )
                if not user:
                    session.add(
                        User(
                            tenant_id=tenant.id,
                            email=account["email"].lower(),
                            display_name=account["name"],
                            roles=account["roles"],
                            groups=account["groups"],
                            password_hash=password_hasher.hash(account["password"]),
                        )
                    )
            await session.commit()
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
