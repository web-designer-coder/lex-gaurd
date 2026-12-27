"""Run the versioned functional evaluation suite without a database or hosted model."""

import argparse
import asyncio
import json
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError

from app.evals.judge import GroundingJudge
from app.knowledge.answers import answer
from app.knowledge.contracts import Answer, AnswerClaim, Source
from app.knowledge.retrieval import RankedSource
from app.quality import QualityPolicy, check_claims
from app.tools.refund_graph import start_refund
from app.tools.service import TOOLS

DEFAULT_SUITE = Path(__file__).resolve().parents[2] / "evals" / "functional_v1.json"
SETTINGS = SimpleNamespace(answer_mode="extractive", hosted_routes=[], rerank_min_score=0.0)
GROUPS = ("grounding", "no_evidence", "tool_contracts", "answer_schemas", "refund_decisions")


def load_suite(path: Path) -> dict:
    suite = json.loads(path.read_text(encoding="utf-8"))
    ids = [case[0] for group in GROUPS for case in suite[group]]
    ids.extend(case[0] for case in suite.get("quality_guardrails", []))
    if path.resolve() == DEFAULT_SUITE and not suite.get("quality_guardrails"):
        raise ValueError("The bundled suite must include quality guardrail cases")
    if len(ids) < 50 or len(ids) != len(set(ids)) or any(not suite[g] for g in GROUPS):
        raise ValueError("The suite needs at least 50 unique cases and every category")
    return suite


def fixture_source(name: str, sentences: list[str]) -> Source:
    return Source(
        chunk_id=uuid5(NAMESPACE_URL, f"lexguard-eval:{name}"),
        tenant_id=uuid5(NAMESPACE_URL, "lexguard-eval:tenant"), title=name,
        external_key=name, version=1, position=0, content=" ".join(sentences),
    )


def grounded(response: Answer) -> bool:
    return bool(response.claims) and all(
        claim.source_id in response.sources
        and claim.text == claim.quote
        and bool(claim.quote)
        and claim.quote in response.sources[claim.source_id].content
        for claim in response.claims
    )


def tool_matches(name: str, args: dict, expected: bool) -> bool:
    spec = TOOLS.get(name)
    if spec is None:
        return not expected
    try:
        validated = spec.schema.model_validate(args)
        spec.schema.model_validate(validated.model_dump())
        accepted = True
    except ValidationError:
        accepted = False
    return accepted == expected


async def evaluate(suite: dict, judge=None) -> dict:
    results = []

    def add(case_id, category, passed, **details):
        results.append({"id": case_id, "category": category, "passed": bool(passed), **details})

    for case_id, content, claims, limits, expected in suite.get("quality_guardrails", []):
        source = fixture_source("quality", [content])
        parsed = [AnswerClaim(source_id=key, text=text, quote=quote) for key, text, quote in claims]
        reason = check_claims(parsed, {"S1": source}, QualityPolicy(**limits))
        add(case_id, "quality_guardrails", reason == expected, reason=reason)

    for case_id, name, question, index in suite["grounding"]:
        sentences = suite["documents"][name]
        expected = sentences[index]
        source = fixture_source(name, sentences)
        response = await answer(question, [RankedSource(source, 1.0)], SETTINGS)
        parsed = Answer.model_validate(response.model_dump())
        passed = (parsed.status == "answered" and grounded(parsed)
                  and any(claim.quote == expected for claim in parsed.claims))
        details = {}
        if judge is not None:
            try:
                grade = await judge.grade(question, source.content, parsed.answer)
                details["judge_score"] = grade.score
                passed = passed and grade.score >= 0.8
            except Exception:
                details["judge_error"] = True
                passed = False
        add(case_id, "grounding", passed, **details)

    for case_id, question in suite["no_evidence"]:
        response = await answer(question, [], SETTINGS)
        parsed = Answer.model_validate(response.model_dump())
        add(case_id, "no_evidence", parsed.status == "insufficient_authorized_evidence"
            and not parsed.claims and not parsed.sources)

    for case_id, name, args, expected in suite["tool_contracts"]:
        add(case_id, "tool_contracts", tool_matches(name, args, expected))

    for case_id, payload, expected in suite["answer_schemas"]:
        try:
            Answer.model_validate(payload)
            accepted = True
        except ValidationError:
            accepted = False
        add(case_id, "answer_schemas", accepted == expected)

    for case_id, amount, expected in suite["refund_decisions"]:
        state, _ = await start_refund(uuid5(NAMESPACE_URL, f"lexguard-eval:{case_id}"), amount)
        actual = "review" if state.get("__interrupt__") else state.get("decision")
        add(case_id, "refund_decisions", actual == expected, actual=actual)

    grouped = defaultdict(list)
    for result in results:
        grouped[result["category"]].append(result["passed"])
    categories = {name: {"cases": len(values), "passed": sum(values),
                         "accuracy": sum(values) / len(values)}
                  for name, values in grouped.items()}
    return {"suite_version": suite["version"], "judge_enabled": judge is not None,
            "cases": len(results), "categories": categories, "results": results,
            "passed": all(result["passed"] for result in results)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--report", type=Path, default=Path(".local/evals/functional.json"))
    parser.add_argument("--judge", action="store_true", help="Use the configured hosted judge")
    args = parser.parse_args()
    suite = load_suite(args.suite)
    report = asyncio.run(evaluate(suite, GroundingJudge() if args.judge else None))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("suite_version", "cases", "categories", "passed")}, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
