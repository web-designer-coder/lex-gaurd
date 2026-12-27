import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.evals.judge import GroundingJudge, JudgeScore
from app.evals.run import DEFAULT_SUITE, evaluate, load_suite, main, tool_matches


def small_suite():
    return {
        "version": "test", "documents": {"policy": ["Returns take five days.", "Shipping takes two days."]},
        "grounding": [["g", "policy", "How long do returns take?", 0]],
        "no_evidence": [["r", "What is the office rent?"]],
        "tool_contracts": [["t", "get_order", {"reference": "order_1"}, True]],
        "answer_schemas": [["s", {"status": "answered", "answer": "Example", "mode": "extractive"}, True]],
        "refund_decisions": [["d", 100001, "review"]],
    }


def test_versioned_suite_has_required_coverage():
    suite = load_suite(DEFAULT_SUITE)
    assert suite["version"] == "1.0.0"
    assert sum(len(suite[key]) for key in (
        "grounding", "no_evidence", "tool_contracts", "answer_schemas", "refund_decisions",
    )) == 70


async def test_gate_fails_on_wrong_expectations():
    suite = small_suite()
    assert (await evaluate(suite))["passed"]
    suite["grounding"][0][3] = 1
    suite["refund_decisions"][0][2] = "automatic"
    report = await evaluate(suite)
    assert not report["passed"]
    assert report["categories"]["grounding"]["accuracy"] == 0
    assert report["categories"]["refund_decisions"]["accuracy"] == 0


async def test_judge_failures_block_the_gate():
    judge = SimpleNamespace(grade=AsyncMock(return_value=JudgeScore(score=0.7, reason="Partial")))
    assert not (await evaluate(small_suite(), judge))["passed"]
    judge.grade.side_effect = RuntimeError("Unavailable")
    report = await evaluate(small_suite(), judge)
    assert not report["passed"]
    assert report["results"][0]["judge_error"]


async def test_judge_parses_structured_result():
    judge = GroundingJudge.__new__(GroundingJudge)
    judge.model, judge.key = "openai/example", "fixture"
    judge.sdk = SimpleNamespace(acompletion=AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"score":1,"reason":"Supported"}'))],
    )))
    assert (await judge.grade("Question", "Evidence", "Answer")).score == 1
    assert judge.sdk.acompletion.await_args.kwargs["num_retries"] == 0


def test_cli_exits_nonzero_and_writes_report_on_regression(tmp_path, monkeypatch):
    suite = load_suite(DEFAULT_SUITE)
    suite["grounding"][0][3] = 4
    source, report = tmp_path / "suite.json", tmp_path / "report.json"
    source.write_text(json.dumps(suite), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval", "--suite", str(source), "--report", str(report)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert not json.loads(report.read_text(encoding="utf-8"))["passed"]


@pytest.mark.parametrize("name,args,expected", [
    ("get_order", {"reference": "order_1"}, True),
    ("get_order", {"reference": ""}, False),
    ("search_tickets", {"query": "delivery", "limit": 50}, True),
])
def test_tool_contract_grader(name, args, expected):
    assert tool_matches(name, args, expected)
