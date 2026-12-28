import json
import re
from contextlib import nullcontext
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import User
from app.knowledge.contracts import Source
from app.knowledge.inference import Inference
from app.knowledge.parsing import tokens

# Materialization establishes the authorized corpus before either ranking path.
AUTHORIZED = """WITH authorized AS MATERIALIZED (
    SELECT c.*, d.title, d.external_key, d.version
    FROM knowledge_chunks c
    JOIN knowledge_documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id
    WHERE c.tenant_id = :tenant AND d.is_current
      AND c.embedding_model = :model
      AND (c.tenant_wide OR c.allowed_roles && CAST(:roles AS text[])
           OR c.allowed_groups && CAST(:groups AS text[]))
)"""
FIELDS = "id, tenant_id, title, external_key, version, position, content"
DENSE_SQL = (
    AUTHORIZED
    + f"""
    SELECT {FIELDS}, 1 - (embedding <=> CAST(:embedding AS vector)) AS score
    FROM authorized ORDER BY embedding <=> CAST(:embedding AS vector), id LIMIT :limit
"""
)
BM25_SQL = (
    AUTHORIZED
    + """,
corpus AS (SELECT count(*)::float AS n, coalesce(avg(token_count), 1)::float AS avgdl
           FROM authorized),
term_stats AS (
    SELECT t.term, count(a.id)::float AS df
    FROM unnest(CAST(:terms AS text[])) AS t(term)
    LEFT JOIN authorized a ON a.term_counts ? t.term
    GROUP BY t.term
), scores AS (
    SELECT a.id, sum(
        ln(1 + (corpus.n - t.df + 0.5) / (t.df + 0.5)) *
        ((a.term_counts ->> t.term)::float * 2.2) /
        ((a.term_counts ->> t.term)::float + 1.2 * (0.25 + 0.75 * a.token_count / corpus.avgdl))
    ) AS score
    FROM authorized a JOIN term_stats t ON a.term_counts ? t.term CROSS JOIN corpus
    WHERE a.tsv @@ to_tsquery('english', :fts_query)
    GROUP BY a.id
)
SELECT a.id, a.tenant_id, a.title, a.external_key, a.version, a.position, a.content, s.score
FROM authorized a JOIN scores s ON s.id = a.id ORDER BY s.score DESC, a.id LIMIT :limit
"""
)


def statement(sql: str):
    params = [bindparam("roles", type_=ARRAY(Text)), bindparam("groups", type_=ARRAY(Text))]
    if ":terms" in sql:
        params.append(bindparam("terms", type_=ARRAY(Text)))
    return text(sql).bindparams(*params)


@dataclass
class RankedSource:
    source: Source
    score: float


def fuse(dense: list[dict], lexical: list[dict], limit: int) -> list[Source]:
    scores: dict[UUID, float] = {}
    rows = {}
    for ranking in (dense, lexical):
        for rank, row in enumerate(ranking, start=1):
            key = row["id"]
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
            rows[key] = row
    ordered = sorted(scores, key=lambda key: (-scores[key], str(key)))[:limit]
    return [
        Source(
            chunk_id=key,
            **{
                field: rows[key][field]
                for field in (
                    "tenant_id",
                    "title",
                    "external_key",
                    "version",
                    "position",
                    "content",
                )
            },
        )
        for key in ordered
    ]


async def retrieve_candidates(
    db: AsyncSession, user: User, question: str, inference: Inference, candidate_limit: int = 20,
    *, use_dense: bool = True, use_lexical: bool = True,
) -> list[Source]:
    params = {
        "tenant": user.tenant_id,
        "model": inference.settings.embedding_model,
        "roles": user.roles,
        "groups": user.groups,
        "limit": candidate_limit,
    }
    dense = []
    if use_dense:
        vector = (await inference.embed([question], query=True))[0]
        dense = list((await db.execute(
            statement(DENSE_SQL), {**params, "embedding": json.dumps(vector)},
        )).mappings())
    raw_terms = (
        list(dict.fromkeys(t for t in tokens(question) if len(t) <= 64))[:24]
        if use_lexical else []
    )
    lexical = []
    if raw_terms:
        terms = await db.scalar(
            text("SELECT tsvector_to_array(to_tsvector('english', :query))"),
            {"query": " ".join(raw_terms)},
        )
    else:
        terms = []
    if terms:
        lexical = list(
            (
                await db.execute(
                    statement(BM25_SQL),
                    {
                        **params,
                        "terms": terms,
                        "fts_query": " | ".join(raw_terms),
                    },
                )
            ).mappings()
        )
    return fuse(dense, lexical, candidate_limit)


async def retrieve(
    db: AsyncSession, user: User, question: str, inference: Inference, candidate_limit: int = 20,
    *, telemetry=None,
) -> list[RankedSource]:
    candidates = await retrieve_candidates(db, user, question, inference, candidate_limit)
    with telemetry.span("knowledge.rerank") if telemetry else nullcontext():
        # Expand an ambiguous duration term while preserving the user's subject.
        # Titles give short policy questions the document context needed by the model.
        rerank_question = re.sub(r"\bwindow\b", "time limit", question, flags=re.IGNORECASE)
        scores = await inference.rerank(
            rerank_question, [f"{c.title}\n{c.content}" for c in candidates],
        )
    if len(scores) != len(candidates):
        raise ValueError("Reranker returned an invalid number of scores")
    ranked = [RankedSource(source, score) for source, score in zip(candidates, scores, strict=True)]
    return sorted(ranked, key=lambda item: (-item.score, str(item.source.chunk_id)))


async def source_by_id(db: AsyncSession, user: User, chunk_id: UUID, model: str) -> Source | None:
    result = await db.execute(
        statement(AUTHORIZED + f" SELECT {FIELDS} FROM authorized WHERE id = :id"),
        {
            "tenant": user.tenant_id,
            "model": model,
            "roles": user.roles,
            "groups": user.groups,
            "id": chunk_id,
        },
    )
    row = result.mappings().first()
    return (
        Source(
            chunk_id=row["id"],
            **{
                k: row[k]
                for k in ("tenant_id", "title", "external_key", "version", "position", "content")
            },
        )
        if row
        else None
    )
