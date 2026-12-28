"""Compare retrieval strategies on synthetic, labeled LexGuard questions."""

import argparse
import asyncio
import json
import math
import platform
from pathlib import Path
from statistics import median
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.db import Database, Tenant, User
from app.knowledge.answers import answer
from app.knowledge.contracts import DocumentInput
from app.knowledge.inference import Inference
from app.knowledge.retrieval import RankedSource, retrieve, retrieve_candidates
from app.knowledge.seed import FIXTURES
from app.knowledge.service import ingest

SUITE = Path(__file__).resolve().parents[2] / "evals" / "retrieval_ablation_v1.json"
STRATEGIES = {
    "keyword": (False, True),
    "vector": (True, False),
    "hybrid": (True, True),
    "hybrid_reranked": (True, True),
}


async def seed(db, suite, inference, tenants):
    """Install the fixed corpus in dedicated benchmark tenants."""
    documents = json.loads(FIXTURES.read_text(encoding="utf-8"))["documents"] + [
        {"version": 1, "tenant_wide": True, **item} for item in suite["additional_documents"]
    ]
    async with db.sessions() as session:
        existing = set((await session.scalars(select(Tenant.slug))).all())
        if existing:
            raise ValueError("Use a fresh migrated database for this benchmark")
        owners = {}
        for name, slug in tenants.items():
            tenant = Tenant(name=slug, slug=slug)
            session.add(tenant)
            await session.flush()
            owners[name] = User(
                tenant_id=tenant.id, email="benchmark@example.test",
                display_name="Benchmark fixture", roles=["admin"], groups=[],
            )
            session.add(owners[name])
        await session.commit()
        for item in documents:
            await ingest(
                session, owners[item["tenant"]],
                DocumentInput.model_validate({k: v for k, v in item.items() if k != "tenant"}),
                inference,
            )
    return len(documents)


def grade(case, response, ranked):
    expected = case.get("document")
    if expected is None:
        return {"correct_refusal": response.status == "insufficient_authorized_evidence"}
    cited = [c for c in response.claims if response.sources[c.source_id].external_key == expected]
    evidence = " ".join(" ".join(claim.text.split()).casefold() for claim in cited)
    return {
        "correct_cited_answer": all(phrase.casefold() in evidence for phrase in case["evidence"]),
        "gold_sources": sum(source.external_key == expected for source in response.sources.values()),
        "all_sources": len(response.sources),
        "hit_at_3": expected in list(dict.fromkeys(
            item.source.external_key for item in ranked
        ))[:3],
    }


async def run(repeats):
    settings = get_settings()
    if (
        settings.app_env != "development"
        or settings.answer_mode != "extractive"
        or make_url(settings.database_url).host not in {"db", "localhost", "127.0.0.1", "::1"}
    ):
        raise SystemExit("Use a local migrated PostgreSQL database in development and extractive mode")
    baseline_settings = settings.model_copy(update={"rerank_min_score": -math.inf})
    suite = json.loads(SUITE.read_text(encoding="utf-8"))
    tenants = {actor["tenant"]: f"ablation-{actor['tenant']}" for actor in suite["actors"].values()}
    db = Database(settings.database_url)
    inference = Inference(settings)
    samples = {strategy: [] for strategy in STRATEGIES}

    try:
        document_count = await seed(db, suite, inference, tenants)
        async with db.sessions() as session:
            ids = {row.slug: row.id for row in (await session.scalars(select(Tenant))).all()}
            users = {
                name: User(tenant_id=ids[tenants[actor["tenant"]]], roles=actor["roles"],
                           groups=actor["groups"])
                for name, actor in suite["actors"].items()
            }

            async def ask(strategy, case):
                user, question = users[case["actor"]], case["question"]
                start = perf_counter()
                if strategy == "hybrid_reranked":
                    ranked = await retrieve(session, user, question, inference)
                    response = await answer(question, ranked, settings)
                else:
                    dense, lexical = STRATEGIES[strategy]
                    sources = await retrieve_candidates(
                        session, user, question, inference, use_dense=dense, use_lexical=lexical,
                    )
                    ranked = [RankedSource(source, 0.0) for source in sources]
                    response = await answer(question, ranked, baseline_settings)
                elapsed = (perf_counter() - start) * 1000
                return {
                    "case": case["id"], "ms": round(elapsed, 3),
                    **grade(case, response, ranked),
                }

            strategies = list(STRATEGIES)
            for strategy in strategies:
                await ask(strategy, suite["cases"][0])
            for repeat in range(repeats):
                for index, case in enumerate(suite["cases"]):
                    offset = (repeat + index) % len(strategies)
                    for strategy in strategies[offset:] + strategies[:offset]:
                        samples[strategy].append(await ask(strategy, case))
    finally:
        await db.engine.dispose()

    results = {}
    for strategy, rows in samples.items():
        # Each case gets one quality vote. Repeats measure latency and check stability.
        quality = {}
        for row in rows:
            verdict = {k: v for k, v in row.items() if k not in {"case", "ms"}}
            if quality.setdefault(row["case"], verdict) != verdict:
                raise RuntimeError(f"Inconsistent verdict for {strategy}/{row['case']}")
        timings = sorted(row["ms"] for row in rows)
        results[strategy] = {
            key: sum(verdict.get(key, 0) for verdict in quality.values())
            for key in ("correct_cited_answer", "correct_refusal", "gold_sources", "all_sources", "hit_at_3")
        } | {
            "median_ms": round(median(timings), 2),
            "p95_ms": round(timings[math.ceil(0.95 * len(timings)) - 1], 2),
        }
    return {
        "suite_version": suite["version"], "documents": document_count,
        "answerable": sum("document" in case for case in suite["cases"]),
        "unanswerable": sum("document" not in case for case in suite["cases"]),
        "repeats": repeats, "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model, "rerank_cutoff": settings.rerank_min_score,
        "inference_threads": settings.inference_threads, "platform": platform.platform(),
        "results": results, "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    report = asyncio.run(run(args.repeats))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}, indent=2))


if __name__ == "__main__":
    main()
