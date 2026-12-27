"""Idempotent synthetic business data for development workspaces."""

import asyncio

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db import Database, Tenant
from app.tools.models import Order, RefundPolicy, Ticket


async def main():
    settings = get_settings()
    if settings.app_env != "development":
        raise SystemExit("Business seeding is disabled outside development")
    db = Database(settings.database_url)
    try:
        async with db.sessions.begin() as session:
            for slug, rows in {
                "acme": [
                    ("order_104", 450000, "ticket_104", "Damaged goods delivery"),
                    ("order_105", 85000, "ticket_105", "Late delivery"),
                ],
                "northstar": [("order_201", 125000, "ticket_201", "Duplicate charge review")],
            }.items():
                tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
                if not tenant:
                    raise ValueError("Run the identity seed first")
                await session.execute(
                    insert(RefundPolicy)
                    .values(
                        tenant_id=tenant.id,
                        summary="Refunds require an order review. Drafts do not issue payments.",
                        currency="INR",
                    )
                    .on_conflict_do_nothing()
                )
                for reference, amount, ticket, subject in rows:
                    await session.execute(
                        insert(Order)
                        .values(
                            tenant_id=tenant.id,
                            reference=reference,
                            total_paise=amount,
                            status="delivered",
                        )
                        .on_conflict_do_nothing()
                    )
                    await session.execute(
                        insert(Ticket)
                        .values(
                            tenant_id=tenant.id,
                            reference=ticket,
                            order_reference=reference,
                            subject=subject,
                            status="open",
                        )
                        .on_conflict_do_nothing()
                    )
        print("Development business data seeded")
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
