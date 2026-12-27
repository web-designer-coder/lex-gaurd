import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select, update

from app.db import User
from app.knowledge.contracts import DocumentInput
from app.knowledge.models import IngestionJob
from app.knowledge.service import DocumentConflict, ingest, lock_document

logger = logging.getLogger("policyguard.ingestion")
LEASE = timedelta(minutes=15)
MAX_ATTEMPTS = 3


async def claim(database):
    now = datetime.now(UTC)
    async with database.sessions.begin() as db:
        job = await db.scalar(select(IngestionJob).where(or_(
            IngestionJob.status == "queued",
            (IngestionJob.status == "running") & (IngestionJob.updated_at < now - LEASE),
        )).order_by(IngestionJob.created_at, IngestionJob.id).with_for_update(skip_locked=True).limit(1))
        if not job:
            return None
        if job.attempts >= MAX_ATTEMPTS:
            job.status, job.error = "failed", "Processing stopped after repeated interruptions."
            job.updated_at = now
            return None
        job.status = "running"
        job.attempts += 1
        job.updated_at = now
        return job.id, job.tenant_id, job.external_key, job.attempts


async def process(database, inference, claimed):
    job_id, tenant_id, external_key, attempt = claimed
    try:
        async with database.sessions() as db:
            await lock_document(db, tenant_id, external_key)
            job = await db.scalar(select(IngestionJob).where(
                IngestionJob.id == job_id, IngestionJob.tenant_id == tenant_id,
            ).with_for_update())
            if not job or job.status != "running" or job.attempts != attempt:
                return
            actor = await db.get(User, job.actor_id)
            if not actor or not actor.active or not {"admin", "knowledge_admin"}.intersection(actor.roles):
                job.status, job.error, job.payload = "cancelled", "Submitter no longer has access.", None
                await db.commit()
                return
            body = DocumentInput.model_validate(job.payload)
            job.updated_at = datetime.now(UTC)
            await ingest(db, actor, body, inference, job=job)
    except Exception as exc:
        logger.warning("Ingestion job failed, job=%s error_type=%s", job_id, type(exc).__name__)
        permanent = isinstance(exc, (DocumentConflict, ValueError))
        async with database.sessions.begin() as db:
            job = await db.get(IngestionJob, job_id, with_for_update=True)
            if job and job.status == "running" and job.attempts == attempt:
                job.status = "failed" if permanent or attempt >= MAX_ATTEMPTS else "queued"
                job.error = str(exc)[:240] if isinstance(exc, DocumentConflict) else (
                    "Document could not be indexed. Check its content and version." if permanent
                    else "Indexing service unavailable. Retry when the service is ready."
                )
                job.updated_at = datetime.now(UTC)


async def run_worker(database, inference):
    while True:
        try:
            claimed = await claim(database)
            if claimed:
                await process(database, inference, claimed)
                continue
        except Exception:
            logger.exception("Ingestion worker unavailable")
        await asyncio.sleep(2)


async def cancel_pending(db, tenant_id: UUID, external_key: str, reason: str):
    await db.execute(update(IngestionJob).where(
        IngestionJob.tenant_id == tenant_id, IngestionJob.external_key == external_key,
        IngestionJob.status.in_(["queued", "running", "failed"]),
    ).values(status="cancelled", payload=None, error=reason, updated_at=datetime.now(UTC)))
