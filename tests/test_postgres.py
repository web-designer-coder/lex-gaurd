"""Integration checks run against the migrated PostgreSQL service in CI."""

import os

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Set TEST_POSTGRES_URL to test PostgreSQL")


async def test_migration_and_readonly_role():
    engine = create_async_engine(URL)
    try:
        async with engine.connect() as conn:
            head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
            assert await conn.scalar(text("SELECT version_num FROM alembic_version")) == head
            assert (
                await conn.scalar(text("SELECT count(*) FROM pg_extension WHERE extname='vector'"))
                == 1
            )
            assert (
                await conn.scalar(
                    text("SELECT rolcanlogin FROM pg_roles WHERE rolname='readonly_agent'")
                )
                is False
            )
            for table in ("users", "login_sessions", "identity_links", "workspace_invitations"):
                allowed = await conn.scalar(
                    text("SELECT has_table_privilege('readonly_agent', :table, 'SELECT')"),
                    {"table": table},
                )
                assert allowed is False
    finally:
        await engine.dispose()
