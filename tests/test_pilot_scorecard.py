import httpx
import pytest

from app.pilot import scorecard


def case():
    return scorecard.PilotCase(id="one", tenant="acme", role="support_agent",
                               question="How long?", source="policy", required_phrases=["30 days"])


def answer():
    return {"status": "answered", "answer": "Within 30 days [S1]",
            "claims": [{"source_id": "S1", "quote": "Within 30 days", "text": "Within 30 days"}],
            "sources": {"S1": {"external_key": "policy", "content": "Within 30 days"}}}


def test_grade_requires_cited_source_and_answer_content():
    assert scorecard.grade(case(), answer())["passed"]
    payload = answer()
    payload["claims"][0]["source_id"] = "missing"
    assert not scorecard.grade(case(), payload)["passed"]
    payload = answer()
    payload["sources"]["S1"]["content"] = "Within 10 days"
    assert not scorecard.grade(case(), payload)["grounded"]
    payload = answer()
    payload["answer"] = "Within 10 days"
    assert not scorecard.grade(case(), payload)["passed"]


def test_summary_gates_and_percentiles():
    results = [{"passed": True, "latency_ms": n, "error": None} for n in range(1, 21)]
    report = scorecard.summarize(results, min_accuracy=1, max_p95_ms=19)
    assert report["p95_ms"] == 19 and report["passed"]
    results[0].update(passed=False, error="request_or_response_error")
    report = scorecard.summarize(results, min_accuracy=1, max_p95_ms=18)
    assert not report["passed"] and not any(report["gates"].values())
    assert not scorecard.summarize([], min_accuracy=0, max_p95_ms=1)["passed"]


async def test_run_uses_api_and_logs_out(monkeypatch):
    paths = []
    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/api/knowledge/query":
            return httpx.Response(200, json=answer())
        return httpx.Response(200, json={})

    client = httpx.AsyncClient
    monkeypatch.setattr(scorecard.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    suite = scorecard.PilotSuite(version="test", cases=[case()])
    accounts = [{"tenant": "acme", "roles": ["support_agent"], "email": "a", "password": "secret"}]
    report = await scorecard.run(suite, accounts, "http://localhost:5173", concurrency=2,
                                 repeats=2, min_accuracy=1, max_p95_ms=10000)
    assert report["passed"] and report["requests"] == 2
    assert paths.count("/api/knowledge/query") == 2
    assert paths[0] == "/api/auth/login" and paths[-1] == "/api/auth/logout"
    assert "secret" not in str(report)


async def test_run_rejects_ambiguous_accounts():
    suite = scorecard.PilotSuite(version="test", cases=[case()])
    with pytest.raises(ValueError, match="Expected one account"):
        await scorecard.run(suite, [], "http://localhost", concurrency=1, repeats=1,
                            min_accuracy=1, max_p95_ms=10000)


def test_default_suite_is_valid():
    suite = scorecard.load_suite(scorecard.DEFAULT_CASES)
    assert len(suite.cases) >= 10
