from uuid import uuid4

from app.config import Settings
from app.knowledge.answers import answer
from app.knowledge.contracts import Source
from app.knowledge.retrieval import RankedSource


def settings():
    return Settings(database_url="sqlite+aiosqlite://", jwt_secret="x" * 32)


def source():
    return Source(chunk_id=uuid4(), tenant_id=uuid4(), title="Damaged goods",
                  external_key="damaged-goods", version=1, position=0,
                  content="For damaged goods, support agents must request photographs of the damage.")


async def test_relevant_slightly_negative_score_returns_citation():
    result = await answer("What evidence should I collect for damaged goods?",
                          [RankedSource(source(), -0.7659)], settings())
    assert result.status == "answered"
    assert "photographs" in result.answer
    assert result.claims[0].source_id in result.sources


async def test_low_relevance_still_returns_no_evidence():
    result = await answer("What is the office rent?", [RankedSource(source(), -11.3)], settings())
    assert result.status == "insufficient_authorized_evidence"
    assert not result.claims
