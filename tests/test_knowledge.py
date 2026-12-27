from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.knowledge.answers import answer, validate_claims
from app.knowledge.contracts import AnswerClaim, DocumentInput, Source
from app.knowledge.evaluate import metrics
from app.knowledge.parsing import chunk_text, parse_file, term_counts
from app.knowledge.retrieval import RankedSource, fuse


def source():
    return Source(
        chunk_id=uuid4(),
        tenant_id=uuid4(),
        title="Refund policy",
        external_key="refund",
        version=1,
        position=0,
        content="Refunds are available for 30 days.",
    )


def test_acl_requires_explicit_scope():
    base = dict(external_key="policy", title="Policy", version=1, content="Policy text")
    with pytest.raises(ValidationError):
        DocumentInput(**base)
    with pytest.raises(ValidationError):
        DocumentInput(**base, tenant_wide=True, sensitivity_label="restricted")
    with pytest.raises(ValidationError):
        DocumentInput(**base, tenant_wide=True, allowed_roles=["admin"])
    assert DocumentInput(**base, allowed_groups=["billing"]).allowed_groups == ["billing"]


def test_parser_chunking_and_bm25_terms():
    assert parse_file("policy.md", b"Refund policy") == "Refund policy"
    with pytest.raises(ValueError):
        parse_file("policy.exe", b"not a document")
    assert chunk_text("one two three four five", size=3, overlap=1) == [
        "one two three",
        "three four five",
    ]
    assert term_counts("Refund refund policy") == {"refund": 2, "policy": 1}
    with pytest.raises(ValueError):
        chunk_text("text", size=2, overlap=2)


def test_fusion_and_metrics():
    s = source()
    row = {"id": s.chunk_id, **s.model_dump(exclude={"chunk_id"})}
    assert fuse([row], [row], 3) == [s]
    recall, ndcg = metrics({"a", "b"}, ["a", "a", "c", "b"], 3)
    assert recall == 1.0 and 0 < ndcg < 1


async def test_answer_citations_and_refusal():
    settings = Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32)
    s = source()
    result = await answer("How long are refunds available?", [RankedSource(s, 2.0)], settings)
    assert result.status == "answered" and result.claims[0].quote in s.content
    assert (
        await answer("Unrelated question", [RankedSource(s, -5)], settings)
    ).status == "insufficient_authorized_evidence"
    assert not validate_claims(
        [AnswerClaim(text="Invented", source_id="S1", quote="Not in source")], {"S1": s}
    )
    assert not validate_claims(
        [AnswerClaim(text="Refunds", source_id="S2", quote=s.content)], {"S1": s}
    )
