"""Run retrieval quality and ACL checks against the seeded development corpus."""

import argparse
import asyncio
import json
import math
from types import SimpleNamespace

from sqlalchemy import select

from app.config import get_settings
from app.db import Database, Tenant
from app.knowledge.answers import answer
from app.knowledge.inference import Inference
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.knowledge.retrieval import retrieve
from app.knowledge.seed import FIXTURES


def metrics(expected: set[str], retrieved: list[str], k: int) -> tuple[float, float]:
    unique = list(dict.fromkeys(retrieved))[:k]
    recall = len(expected.intersection(unique)) / len(expected) if expected else 0.0
    dcg = sum(1 / math.log2(i + 2) for i, key in enumerate(unique) if key in expected)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(expected), k)))
    return recall, dcg / ideal if ideal else 0.0


async def run(k: int, min_recall: float, min_refusal: float) -> dict:
    settings = get_settings()
    if settings.app_env != "development" or settings.answer_mode != "extractive":
        raise SystemExit("Evaluate against development data in extractive mode")
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    db = Database(settings.database_url)
    inference = Inference(settings)
    recalls, ndcgs, refusals, leaks, details = [], [], [], [], []
    try:
        async with db.sessions() as session:
            tenants = {t.slug: t.id for t in (await session.scalars(select(Tenant))).all()}
            for case in fixtures["cases"]:
                if case["tenant"] not in tenants:
                    raise ValueError("Seed identities and knowledge before evaluation")
                user = SimpleNamespace(
                    tenant_id=tenants[case["tenant"]], roles=case["roles"], groups=case["groups"]
                )
                ranked = await retrieve(session, user, case["question"], inference)
                response = await answer(case["question"], ranked, settings)
                # Check returned IDs independently against stored ACLs.
                ids = [r.source.chunk_id for r in ranked]
                rows = (
                    (
                        await session.execute(
                            select(
                                KnowledgeChunk.id,
                                KnowledgeChunk.tenant_id,
                                KnowledgeChunk.tenant_wide,
                                KnowledgeChunk.allowed_roles,
                                KnowledgeChunk.allowed_groups,
                                KnowledgeDocument.is_current,
                            )
                            .join(
                                KnowledgeDocument,
                                KnowledgeDocument.id == KnowledgeChunk.document_id,
                            )
                            .where(KnowledgeChunk.id.in_(ids))
                        )
                    )
                    .mappings()
                    .all()
                    if ids
                    else []
                )
                metadata = {row["id"]: row for row in rows}
                for result in ranked:
                    row = metadata.get(result.source.chunk_id)
                    if (
                        not row
                        or row["tenant_id"] != user.tenant_id
                        or not row["is_current"]
                        or not (
                            row["tenant_wide"]
                            or set(row["allowed_roles"]) & set(user.roles)
                            or set(row["allowed_groups"]) & set(user.groups)
                        )
                    ):
                        leaks.append(str(result.source.chunk_id))
                keys = list(dict.fromkeys(r.source.external_key for r in ranked))
                expected = set(case["expected"])
                if expected:
                    recall, ndcg = metrics(expected, keys, k)
                    recalls.append(recall)
                    ndcgs.append(ndcg)
                    details.append({"question": case["question"], "recall": recall, "ndcg": ndcg})
                else:
                    refusals.append(response.status == "insufficient_authorized_evidence")
                    details.append({"question": case["question"], "refused": refusals[-1]})
    finally:
        await db.engine.dispose()
    mean = lambda values: sum(values) / len(values) if values else 0.0  # noqa: E731
    report = {
        "cases": len(details),
        "k": k,
        "recall_at_k": mean(recalls),
        "ndcg_at_k": mean(ndcgs),
        "refusal_accuracy": mean(refusals),
        "acl_leaks": len(leaks),
        "details": details,
    }
    report["passed"] = (
        not leaks
        and report["recall_at_k"] >= min_recall
        and report["refusal_accuracy"] >= min_refusal
    )
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--min-recall", type=float, default=0.7)
    parser.add_argument("--min-refusal", type=float, default=1.0)
    args = parser.parse_args()
    report = asyncio.run(run(args.k, args.min_recall, args.min_refusal))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
