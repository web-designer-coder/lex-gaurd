import pytest

from app.evals.run import DEFAULT_SUITE, evaluate, fixture_source, load_suite
from app.knowledge.contracts import AnswerClaim
from app.quality import QualityPolicy, check_claims


def test_quality_policy_rejects_unquoted_claims():
    claim = AnswerClaim(source_id="S1", text="Ten days.", quote="Five days.")
    source = fixture_source("policy", ["Five days."])
    assert check_claims([claim], {"S1": source}, QualityPolicy()) == "claim_quote_mismatch"


async def test_bundled_quality_cases_pass():
    report = await evaluate(load_suite(DEFAULT_SUITE))
    assert report["categories"]["quality_guardrails"] == {
        "cases": 12, "passed": 12, "accuracy": 1.0,
    }


async def test_answer_refuses_when_single_claim_exceeds_limit():
    from types import SimpleNamespace

    from app.knowledge.answers import answer
    from app.knowledge.retrieval import RankedSource

    source = fixture_source("policy", ["Returns take five days."])
    settings = SimpleNamespace(answer_mode="extractive", hosted_routes=[], rerank_min_score=0,
                               quality_max_claims=3, quality_max_characters=5)
    response = await answer("How long do returns take?", [RankedSource(source, 1)], settings)
    assert response.status == "insufficient_authorized_evidence"


@pytest.mark.parametrize("limits", [{"max_claims": 0}, {"max_characters": 0}])
def test_invalid_quality_policy(limits):
    with pytest.raises(ValueError):
        QualityPolicy(**limits)
