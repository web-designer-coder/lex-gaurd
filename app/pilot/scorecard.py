"""Measure answers and latency through the running workspace API."""

import argparse
import asyncio
import json
import math
import statistics
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

DEFAULT_CASES = Path(__file__).resolve().parents[2] / "evals" / "pilot_v1.json"


class PilotCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=100)
    tenant: str = Field(min_length=1)
    role: str = Field(min_length=1)
    question: str = Field(min_length=3, max_length=2000)
    source: str = Field(min_length=1)
    required_phrases: list[str] = Field(min_length=1)


class PilotSuite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    cases: list[PilotCase] = Field(min_length=1, max_length=500)


def load_suite(path: Path) -> PilotSuite:
    suite = PilotSuite.model_validate_json(path.read_text(encoding="utf-8"))
    if len({case.id for case in suite.cases}) != len(suite.cases):
        raise ValueError("Pilot case IDs must be unique")
    if any(not phrase.strip() for case in suite.cases for phrase in case.required_phrases):
        raise ValueError("Required phrases cannot be blank")
    return suite


def normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def grade(case: PilotCase, payload: dict) -> dict:
    sources = payload.get("sources") or {}
    claims = payload.get("claims") or []
    if not isinstance(sources, dict) or not isinstance(claims, list):
        return {"answered": False, "source_match": False, "grounded": False,
                "phrases_match": False, "passed": False}
    answered = payload.get("status") == "answered"
    source_match = any(
        isinstance(c, dict) and isinstance(c.get("source_id"), str)
        and isinstance(sources.get(c["source_id"]), dict)
        and sources[c["source_id"]].get("external_key") == case.source for c in claims
    )
    grounded = bool(claims) and all(
        isinstance(c, dict) and isinstance(c.get("source_id"), str)
        and isinstance(c.get("quote"), str) and bool(c["quote"].strip())
        and c.get("text") == c["quote"]
        and c["quote"] in str(payload.get("answer", ""))
        and isinstance(sources.get(c["source_id"]), dict)
        and c["quote"] in str(sources[c["source_id"]].get("content", ""))
        for c in claims
    )
    answer_text = normalized(str(payload.get("answer", "")))
    phrases_match = all(normalized(phrase) in answer_text for phrase in case.required_phrases)
    return {"answered": answered, "source_match": source_match, "grounded": grounded,
            "phrases_match": phrases_match,
            "passed": answered and source_match and grounded and phrases_match}


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(fraction * len(values)) - 1)]


def summarize(results: list[dict], *, min_accuracy: float, max_p95_ms: float) -> dict:
    latencies = [r["latency_ms"] for r in results]
    passed = sum(r["passed"] for r in results)
    accuracy = passed / len(results) if results else 0.0
    p95 = percentile(latencies, 0.95)
    errors = sum(bool(r.get("error")) for r in results)
    gates = {"accuracy": bool(results) and accuracy >= min_accuracy,
             "latency": p95 is not None and p95 <= max_p95_ms,
             "http_errors": errors == 0 and bool(results)}
    return {"requests": len(results), "passed_cases": passed, "accuracy": accuracy,
            "errors": errors, "p50_ms": statistics.median(latencies) if latencies else None,
            "p95_ms": p95, "thresholds": {"min_accuracy": min_accuracy,
            "max_p95_ms": max_p95_ms}, "gates": gates, "passed": all(gates.values())}


async def run(suite: PilotSuite, accounts: list[dict], base: str, *, concurrency: int,
              repeats: int, min_accuracy: float, max_p95_ms: float) -> dict:
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path not in {"", "/"}:
        raise ValueError("Base URL must be an HTTP(S) origin")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Base URL must not contain credentials, query or fragment")
    if not 1 <= concurrency <= 20 or not 1 <= repeats <= 20:
        raise ValueError("Concurrency and repeats must be between 1 and 20")
    if not 0 <= min_accuracy <= 1 or max_p95_ms <= 0:
        raise ValueError("Invalid gate thresholds")
    base = base.rstrip("/")
    keys = sorted({(case.tenant, case.role) for case in suite.cases})
    selected = {}
    for tenant, role in keys:
        matches = [a for a in accounts if a.get("tenant") == tenant and role in a.get("roles", [])]
        if len(matches) != 1:
            raise ValueError(f"Expected one account for {tenant}/{role}; found {len(matches)}")
        selected[tenant, role] = matches[0]
    clients = {}
    logged_in = set()
    semaphore = asyncio.Semaphore(concurrency)

    async def request(case: PilotCase, iteration: int) -> dict:
        async with semaphore:
            started = perf_counter()
            try:
                response = await clients[case.tenant, case.role].post(
                    "/api/knowledge/query", json={"question": case.question})
                response.raise_for_status()
                result = grade(case, response.json())
                error = None
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                result = {"passed": False}
                error = "request_or_response_error"
            return {"id": case.id, "iteration": iteration, **result, "error": error,
                    "latency_ms": round((perf_counter() - started) * 1000, 2)}

    try:
        for key, account in selected.items():
            client = httpx.AsyncClient(base_url=base, headers={"Origin": base}, timeout=90)
            clients[key] = client
            response = await client.post("/api/auth/login", json={
                "tenant": account["tenant"], "email": account["email"],
                "password": account["password"],
            })
            response.raise_for_status()
            logged_in.add(key)
        results = await asyncio.gather(*(request(case, iteration)
            for iteration in range(1, repeats + 1) for case in suite.cases))
    finally:
        for key, client in clients.items():
            try:
                if key in logged_in:
                    await client.post("/api/auth/logout")
            except httpx.HTTPError:
                pass
            finally:
                await client.aclose()
    return {"suite_version": suite.version, "created_at": datetime.now(UTC).isoformat(),
            "concurrency": concurrency, "repeats": repeats,
            **summarize(results, min_accuracy=min_accuracy, max_p95_ms=max_p95_ms),
            "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://localhost:5173")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--accounts", type=Path, default=Path(".local/credentials.json"))
    parser.add_argument("--report", type=Path, default=Path(".local/pilot/scorecard.json"))
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--min-accuracy", type=float, default=0.9)
    parser.add_argument("--max-p95-ms", type=float, default=15000)
    args = parser.parse_args()
    try:
        report = asyncio.run(run(load_suite(args.cases),
            json.loads(args.accounts.read_text(encoding="utf-8")), args.base,
            concurrency=args.concurrency, repeats=args.repeats,
            min_accuracy=args.min_accuracy, max_p95_ms=args.max_p95_ms))
    except (OSError, ValueError, KeyError, httpx.HTTPError) as exc:
        # Avoid printing credentials, request bodies or provider response content.
        parser.exit(2, f"Pilot setup failed ({type(exc).__name__}). Check configuration and readiness.\n")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in (
        "requests", "accuracy", "errors", "p50_ms", "p95_ms", "gates", "passed")}, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
