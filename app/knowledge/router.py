import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from app.auth import current_user, get_db
from app.db import User
from app.knowledge.answers import answer
from app.knowledge.contracts import Answer, DocumentInput, DocumentReceipt, QueryInput, Source
from app.knowledge.inference import InferenceUnavailable
from app.knowledge.models import IngestionJob
from app.knowledge.parsing import parse_file
from app.knowledge.retrieval import retrieve, source_by_id
from app.knowledge.service import DocumentConflict, ingest, lock_document
from app.privacy import PrivacyUnavailable
from app.telemetry import request_span
from app.trace_store import capture_trace

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
MAX_FILE_BYTES = 5 * 1024 * 1024


async def ingestor(user: User = Depends(current_user)) -> User:
    if not {"admin", "knowledge_admin"}.intersection(user.roles):
        raise HTTPException(403, "Knowledge administration permission required")
    return user


def job_view(job):
    return {key: getattr(job, key) for key in (
        "id", "external_key", "version", "status", "attempts", "error", "result", "created_at", "updated_at",
    )}


async def queue_document(body: DocumentInput, user: User, db: AsyncSession):
    await lock_document(db, user.tenant_id, body.external_key)
    existing = await db.scalar(select(IngestionJob.id).where(
        IngestionJob.tenant_id == user.tenant_id, IngestionJob.external_key == body.external_key,
        IngestionJob.status.in_(["queued", "running"]),
    ).limit(1))
    if existing:
        raise HTTPException(409, "A document job is already running for this key")
    job = IngestionJob(tenant_id=user.tenant_id, actor_id=user.id, external_key=body.external_key,
                       version=body.version, payload=body.model_dump(mode="json"),
                       status="queued", attempts=0)
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job_view(job)


@router.post("/jobs", status_code=202)
async def submit_job(body: DocumentInput, user: User = Depends(ingestor), db: AsyncSession = Depends(get_db)):
    return await queue_document(body, user, db)


@router.post("/jobs/upload", status_code=202)
async def submit_file_job(
    metadata: Annotated[str, Form()], file: Annotated[UploadFile, File()],
    user: User = Depends(ingestor), db: AsyncSession = Depends(get_db),
):
    try:
        data = await file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "File exceeds the 5 MiB limit")
        content = await asyncio.to_thread(parse_file, file.filename or "", data)
        body = DocumentInput.model_validate({**json.loads(metadata), "content": content})
    except HTTPException:
        raise
    except (ValueError, TypeError, ValidationError, UnicodeError) as exc:
        raise HTTPException(422, "Invalid file or document metadata") from exc
    except Exception as exc:
        raise HTTPException(422, "Unable to parse document") from exc
    return await queue_document(body, user, db)


@router.get("/jobs")
async def jobs(user: User = Depends(ingestor), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(IngestionJob).where(
        IngestionJob.tenant_id == user.tenant_id,
    ).order_by(IngestionJob.created_at.desc(), IngestionJob.id.desc()).limit(50))).all()
    return {"jobs": [job_view(row) for row in rows]}


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: UUID, user: User = Depends(ingestor), db: AsyncSession = Depends(get_db)):
    job = await db.scalar(select(IngestionJob).where(
        IngestionJob.id == job_id, IngestionJob.tenant_id == user.tenant_id,
    ))
    if not job:
        raise HTTPException(404, "Job not found")
    await lock_document(db, user.tenant_id, job.external_key)
    job = await db.scalar(select(IngestionJob).where(IngestionJob.id == job_id).with_for_update()
                          .execution_options(populate_existing=True))
    if job.status != "failed" or not job.payload:
        raise HTTPException(409, "Only failed jobs can be retried")
    if await db.scalar(select(IngestionJob.id).where(
        IngestionJob.tenant_id == user.tenant_id, IngestionJob.external_key == job.external_key,
        IngestionJob.status.in_(["queued", "running"]), IngestionJob.id != job.id,
    ).limit(1)):
        raise HTTPException(409, "A document job is already running for this key")
    job.status, job.attempts, job.error, job.actor_id = "queued", 0, None, user.id
    job.updated_at = datetime.now(UTC)
    await db.commit()
    return job_view(job)


@router.post("/documents", response_model=DocumentReceipt)
async def add_document(
    body: DocumentInput,
    request: Request,
    user: User = Depends(ingestor),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await ingest(db, user, body, request.app.state.inference)
    except DocumentConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except InferenceUnavailable as exc:
        raise HTTPException(503, "Embedding service unavailable") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/documents/upload", response_model=DocumentReceipt)
async def upload_document(
    request: Request,
    metadata: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    user: User = Depends(ingestor),
    db: AsyncSession = Depends(get_db),
):
    try:
        data = await file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "File exceeds the 5 MiB limit")
        content = await asyncio.to_thread(parse_file, file.filename or "", data)
        body = DocumentInput.model_validate({**json.loads(metadata), "content": content})
    except (ValueError, TypeError, ValidationError, UnicodeError) as exc:
        raise HTTPException(422, "Invalid file or document metadata") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Unable to parse document") from exc
    return await add_document(body, request, user, db)


@router.post("/query", response_model=Answer)
async def query(
    body: QueryInput,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = None
        async for event in query_events(body, request, user, db):
            if event["type"] == "answer":
                result = event["answer"]
        return result
    except (InferenceUnavailable, PrivacyUnavailable) as exc:
        raise HTTPException(503, "Answer service unavailable. Try again later.") from exc


async def query_events(body, request, user, db):
    tenant_id = user.tenant_id
    telemetry = request.app.state.telemetry
    async with capture_trace(telemetry, request.app.state.redis, tenant_id, "knowledge.query"):
        yield {"type": "stage", "stage": "retrieving"}
        with request_span(request, "knowledge.retrieval"):
            ranked = await retrieve(db, user, body.question, request.app.state.inference, telemetry=telemetry)
        await db.rollback()
        yield {"type": "stage", "stage": "selecting"}
        result = await answer(
            body.question, ranked, request.app.state.settings,
            tenant_id=tenant_id, gateway=request.app.state.model_gateway,
        )
        yield {"type": "answer", "answer": result.model_dump(mode="json")}


@router.post("/query/stream")
async def stream_query(
    body: QueryInput, request: Request, user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    async def events():
        try:
            async for event in query_events(body, request, user, db):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception:
            # The headers may already be sent. Send a content-free terminal error.
            yield json.dumps({"type": "error", "message": "Answer service unavailable. Try again later."}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={
        "Cache-Control": "no-store", "X-Accel-Buffering": "no",
    })


@router.get("/sources/{chunk_id}", response_model=Source)
async def source(
    chunk_id: UUID,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await source_by_id(db, user, chunk_id, request.app.state.settings.embedding_model)
    if not result:
        raise HTTPException(404, "Source not found")
    return result
