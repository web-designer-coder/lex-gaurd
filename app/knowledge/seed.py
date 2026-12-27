"""Explicit development-only knowledge fixtures."""

import asyncio
import json
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.db import Database, Tenant, User
from app.knowledge.contracts import DocumentInput
from app.knowledge.inference import Inference
from app.knowledge.service import ingest

FIXTURES = Path(__file__).with_name("fixtures.json")


async def main():
    settings = get_settings()
    if settings.app_env != "development":
        raise SystemExit("Knowledge seeding is disabled outside development")
    db = Database(settings.database_url)
    inference = Inference(settings)
    try:
        for item in json.loads(FIXTURES.read_text(encoding="utf-8"))["documents"]:
            async with db.sessions() as session:
                user = await session.scalar(
                    select(User)
                    .join(Tenant)
                    .where(Tenant.slug == item["tenant"], User.active.is_(True))
                    .order_by(User.id)
                    .limit(1)
                )
                if not user:
                    raise SystemExit(f"Seed identity accounts for {item['tenant']} first")
                body = DocumentInput.model_validate(
                    {k: v for k, v in item.items() if k != "tenant"}
                )
                receipt = await ingest(session, user, body, inference)
                print(
                    f"{item['tenant']}/{receipt.external_key} v{receipt.version}: "
                    f"{'unchanged' if receipt.unchanged else 'indexed'}"
                )
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
