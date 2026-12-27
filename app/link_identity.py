"""Provision an OIDC subject for an existing user from a trusted operator shell."""

import argparse
import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db import Database, IdentityLink, Tenant, User


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()
    settings = get_settings()
    if not settings.oidc_issuer:
        raise SystemExit("Configure OIDC_ISSUER first")
    db = Database(settings.database_url)
    try:
        async with db.sessions() as session:
            user = await session.scalar(
                select(User)
                .join(Tenant)
                .where(
                    Tenant.slug == args.workspace,
                    User.email == args.email.strip().lower(),
                    User.active.is_(True),
                )
            )
            if not user:
                raise SystemExit("Active user not found in workspace")
            existing = await session.get(IdentityLink, (settings.oidc_issuer, args.subject))
            if existing and existing.user_id != user.id:
                raise SystemExit("Subject is already linked to another user")
            if not existing:
                session.add(
                    IdentityLink(issuer=settings.oidc_issuer, subject=args.subject, user_id=user.id)
                )
                await session.commit()
            print("Identity link is provisioned")
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
