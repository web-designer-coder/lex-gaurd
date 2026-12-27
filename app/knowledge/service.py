import hashlib
import json

from sqlalchemy import BigInteger, Text, bindparam, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import User
from app.knowledge.contracts import DocumentInput, DocumentReceipt
from app.knowledge.inference import Inference
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.knowledge.parsing import chunk_text, content_hash


class DocumentConflict(ValueError):
    pass


async def lock_document(db: AsyncSession, tenant_id, external_key: str):
    lock_bytes = hashlib.sha256(f"{tenant_id}:{external_key}".encode()).digest()[:8]
    lock_key = int.from_bytes(lock_bytes, "big", signed=True)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:key)").bindparams(
            bindparam("key", type_=BigInteger)
        ),
        {"key": lock_key},
    )


async def lexical_counts(db: AsyncSession, chunks: list[str]) -> list[dict[str, int]]:
    # Use PostgreSQL's own parser and stemmer for both stored TF and query lexemes.
    sql = text("""SELECT x.ordinality,
        coalesce(jsonb_object_agg(v.lexeme, cardinality(v.positions))
            FILTER (WHERE v.lexeme IS NOT NULL), '{}'::jsonb) AS counts
        FROM unnest(CAST(:chunks AS text[])) WITH ORDINALITY AS x(content, ordinality)
        LEFT JOIN LATERAL unnest(to_tsvector('english', x.content)) AS v ON true
        GROUP BY x.ordinality ORDER BY x.ordinality""").bindparams(
        bindparam("chunks", type_=ARRAY(Text))
    )
    rows = (await db.execute(sql, {"chunks": chunks})).mappings().all()
    return [row["counts"] for row in rows]


async def ingest(
    db: AsyncSession, user: User, body: DocumentInput, inference: Inference, *, job=None
) -> DocumentReceipt:
    chunks = chunk_text(body.content)
    if not chunks:
        raise ValueError("Document must contain searchable text")
    if len(chunks) > 512:
        raise ValueError("Document exceeds the 512 chunk limit")
    digest = content_hash(body.content)
    metadata = body.model_dump(exclude={"content"}) | {
        "embedding_model": inference.settings.embedding_model
    }
    meta_hash = content_hash(json.dumps(metadata, sort_keys=True))
    # Do inference before taking the per-document transaction lock.
    vectors = await inference.embed(chunks)
    counts = await lexical_counts(db, chunks)
    indexed = [
        (content, vector, terms)
        for content, vector, terms in zip(chunks, vectors, counts, strict=True)
        if terms
    ]
    if not indexed:
        raise ValueError("Document must contain searchable English terms")
    await lock_document(db, user.tenant_id, body.external_key)
    existing = await db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.tenant_id == user.tenant_id,
            KnowledgeDocument.external_key == body.external_key,
            KnowledgeDocument.version == body.version,
        )
    )
    if existing:
        if existing.content_hash != digest or existing.metadata_hash != meta_hash:
            raise DocumentConflict("This version already exists with different content or metadata")
        count = await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == existing.id)
        )
        receipt = DocumentReceipt(
            id=existing.id,
            external_key=body.external_key,
            version=body.version,
            chunks=count,
            unchanged=True,
        )
        if job is not None:
            job.status, job.result, job.payload = "completed", receipt.model_dump(mode="json"), None
        await db.commit()
        return receipt
    latest = await db.scalar(
        select(func.max(KnowledgeDocument.version)).where(
            KnowledgeDocument.tenant_id == user.tenant_id,
            KnowledgeDocument.external_key == body.external_key,
        )
    )
    if latest is not None and body.version <= latest:
        raise DocumentConflict("New versions must be greater than the latest version")
    await db.execute(
        update(KnowledgeDocument)
        .where(
            KnowledgeDocument.tenant_id == user.tenant_id,
            KnowledgeDocument.external_key == body.external_key,
            KnowledgeDocument.is_current.is_(True),
        )
        .values(is_current=False)
    )
    doc = KnowledgeDocument(
        tenant_id=user.tenant_id,
        external_key=body.external_key,
        title=body.title,
        version=body.version,
        sensitivity_label=body.sensitivity_label,
        content_hash=digest,
        metadata_hash=meta_hash,
        is_current=True,
    )
    db.add(doc)
    await db.flush()
    for position, (content, vector, counts) in enumerate(indexed):
        db.add(
            KnowledgeChunk(
                tenant_id=user.tenant_id,
                document_id=doc.id,
                position=position,
                content=content,
                tenant_wide=body.tenant_wide,
                allowed_roles=sorted(set(body.allowed_roles)),
                allowed_groups=sorted(set(body.allowed_groups)),
                embedding_model=inference.settings.embedding_model,
                embedding=vector,
                term_counts=counts,
                token_count=sum(counts.values()),
            )
        )
    receipt = DocumentReceipt(
        id=doc.id,
        external_key=body.external_key,
        version=body.version,
        chunks=len(indexed),
        unchanged=False,
    )
    if job is not None:
        job.status, job.result, job.payload = "completed", receipt.model_dump(mode="json"), None
    await db.commit()
    return receipt
