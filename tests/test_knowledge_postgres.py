"""Exercise real SQL filtering, BM25, pgvector and version replacement on a dedicated test DB."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete

from app.db import Database, Tenant, User
from app.knowledge.contracts import DocumentInput
from app.knowledge.jobs import cancel_pending, claim, process
from app.knowledge.models import IngestionJob, KnowledgeChunk, KnowledgeDocument
from app.knowledge.retrieval import BM25_SQL, retrieve, source_by_id, statement
from app.knowledge.service import DocumentConflict, ingest

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Set TEST_POSTGRES_URL to a migrated test database")


class FakeInference:
    settings = SimpleNamespace(embedding_model="test-384")

    def __init__(self):
        self.seen = []

    async def embed(self, texts, *, query=False):
        return [[1.0] + [0.0] * 383 for _ in texts]

    async def rerank(self, query, texts):
        self.seen.extend(texts)
        return [1.0] * len(texts)


async def test_background_ingestion_retries_and_cancellation():
    db = Database(URL)
    try:
        async with db.sessions.begin() as session:
            tenant = Tenant(slug=f"jobs-{uuid4()}", name="Jobs")
            session.add(tenant)
            await session.flush()
            actor = User(tenant_id=tenant.id, email="admin@example.test", display_name="Admin",
                         roles=["admin"], groups=[])
            session.add(actor)
            await session.flush()
            body = DocumentInput(external_key="policy", title="Policy", version=1, tenant_wide=True,
                                 content="Refunds are available within thirty days.")
            job = IngestionJob(tenant_id=tenant.id, actor_id=actor.id, external_key=body.external_key,
                               version=1, status="queued", attempts=0, payload=body.model_dump(mode="json"))
            session.add(job)
            await session.flush()
            job_id, tenant_id = job.id, tenant.id
        first = await claim(db)
        assert first and first[0] == job_id
        class BrokenInference(FakeInference):
            async def embed(self, texts, *, query=False):
                raise RuntimeError("network-secret")
        await process(db, BrokenInference(), first)
        async with db.sessions() as session:
            failed = await session.get(IngestionJob, job_id)
            assert failed.status == "queued" and "network-secret" not in failed.error
        second = await claim(db)
        await process(db, FakeInference(), second)
        async with db.sessions() as session:
            completed = await session.get(IngestionJob, job_id)
            assert completed.status == "completed" and completed.payload is None
            assert completed.result["chunks"] > 0
        async with db.sessions.begin() as session:
            waiting = IngestionJob(tenant_id=tenant_id, actor_id=actor.id, external_key="policy",
                                   version=2, status="queued", attempts=0, payload=body.model_dump(mode="json"))
            session.add(waiting)
            await session.flush()
            waiting_id = waiting.id
            await cancel_pending(session, tenant_id, "policy", "Permissions changed")
        async with db.sessions() as session:
            cancelled = await session.get(IngestionJob, waiting_id)
            assert cancelled.status == "cancelled" and cancelled.payload is None
    finally:
        await db.engine.dispose()


async def test_permissions_versions_and_idempotency():
    db = Database(URL)
    ids = [uuid4(), uuid4()]
    inference = FakeInference()
    try:
        async with db.sessions() as session:
            session.add_all(
                [
                    Tenant(id=ids[0], slug=f"test-{ids[0]}", name="Test A"),
                    Tenant(id=ids[1], slug=f"test-{ids[1]}", name="Test B"),
                ]
            )
            await session.commit()
            a = SimpleNamespace(tenant_id=ids[0], roles=["support"], groups=["help"])
            b = SimpleNamespace(tenant_id=ids[1], roles=["support"], groups=[])
            public = DocumentInput(
                external_key="policy",
                title="Policy",
                version=1,
                tenant_wide=True,
                content="Refunds take five days.",
            )
            receipt = await ingest(session, a, public, inference)
            assert (await ingest(session, a, public, inference)).unchanged
            await ingest(
                session,
                a,
                DocumentInput(
                    external_key="secret",
                    title="Secret",
                    version=1,
                    sensitivity_label="restricted",
                    allowed_roles=["executive"],
                    content="Private bonus formula.",
                ),
                inference,
            )
            await ingest(
                session,
                b,
                DocumentInput(
                    external_key="policy",
                    title="Other policy",
                    version=1,
                    tenant_wide=True,
                    content="Other tenant refund rules.",
                ),
                inference,
            )
            ranked = await retrieve(session, a, "refund days", inference)
            assert ranked and all(r.source.tenant_id == ids[0] for r in ranked)
            assert all("Private bonus" not in s and "Other tenant" not in s for s in inference.seen)
            lexical = (
                (
                    await session.execute(
                        statement(BM25_SQL),
                        {
                            "tenant": ids[0],
                            "model": "test-384",
                            "roles": a.roles,
                            "groups": a.groups,
                            "terms": ["refund"],
                            "fts_query": "refunds",
                            "limit": 10,
                        },
                    )
                )
                .mappings()
                .all()
            )
            assert lexical and all(
                row["tenant_id"] == ids[0] and row["score"] > 0 for row in lexical
            )
            chunk_id = ranked[0].source.chunk_id
            assert await source_by_id(session, b, chunk_id, "test-384") is None
            with pytest.raises(DocumentConflict):
                await ingest(
                    session, a, public.model_copy(update={"content": "Changed"}), inference
                )
            await session.rollback()
            await ingest(
                session,
                a,
                DocumentInput(
                    external_key="policy",
                    title="Policy",
                    version=2,
                    sensitivity_label="restricted",
                    allowed_groups=["billing"],
                    content="New refund rules.",
                ),
                inference,
            )
            assert await source_by_id(session, a, chunk_id, "test-384") is None
            assert not await retrieve(session, a, "refund days", inference)
            billing = SimpleNamespace(tenant_id=ids[0], roles=[], groups=["billing"])
            assert (await retrieve(session, billing, "refund rules", inference))[
                0
            ].source.version == 2
            assert receipt.id is not None
    finally:
        async with db.sessions() as session:
            await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.tenant_id.in_(ids)))
            await session.execute(
                delete(KnowledgeDocument).where(KnowledgeDocument.tenant_id.in_(ids))
            )
            await session.execute(delete(User).where(User.tenant_id.in_(ids)))
            await session.execute(delete(Tenant).where(Tenant.id.in_(ids)))
            await session.commit()
        await db.engine.dispose()
