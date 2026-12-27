from __future__ import annotations

import re
from typing import TYPE_CHECKING
from uuid import UUID

from app.config import Settings
from app.knowledge.contracts import Answer, AnswerClaim, Source
from app.knowledge.parsing import tokens
from app.knowledge.retrieval import RankedSource
from app.privacy import scrub_batch
from app.quality import QualityPolicy, check_claims
from app.untrusted import contains_control_text

if TYPE_CHECKING:
    from app.model_gateway import ModelGateway

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
ANSWER_SENTENCES = 3
ANSWER_CHARACTERS = 900
STOP_WORDS = frozenset(
    "a an and are as at be by can do does for from how in is it of on or should that the "
    "their this to was what when where which who will with you your "
    "take takes day days business".split()
)


def refusal(mode: str) -> Answer:
    return Answer(
        status="insufficient_authorized_evidence",
        mode=mode,
        answer="Insufficient authorized evidence to answer this question.",
    )


def content_terms(text: str) -> set[str]:
    def normalize(word: str) -> str:
        if len(word) > 5 and word.endswith("ed"):
            return word[:-2]
        return word[:-1] if len(word) > 4 and word.endswith("s") else word
    return {normalize(word) for word in tokens(text) if word not in STOP_WORDS}


def extract_claims(question: str, sources: dict[str, Source]) -> list[AnswerClaim]:
    query_terms = content_terms(question)
    # Inflected actions carry more intent than generic nouns such as "ticket".
    action_terms = {word[:-2] for word in tokens(question) if len(word) > 5 and word.endswith("ed")}
    candidates = []
    for rank, (source_id, source) in enumerate(sources.items()):
        for position, sentence in enumerate(SENTENCE_END.split(source.content)):
            quote = sentence[:600].strip()
            if quote:
                terms = content_terms(quote)
                overlap = len(query_terms & terms) + len(action_terms & terms)
                candidates.append((rank, position, source_id, quote, terms, overlap))
    if not candidates:
        return []

    # Start with the best sentence in the highest-ranked source, then add nearby
    # supporting detail only when it shares meaningful terms with the question or lead.
    first = min(candidates, key=lambda c: (c[0], -c[5], c[1]))
    chosen = [first]
    remaining = [c for c in candidates if c != first]
    while remaining and len(chosen) < ANSWER_SENTENCES:
        eligible = []
        for candidate in remaining:
            rank, position, _, quote, terms, overlap = candidate
            related = len(terms & first[4])
            nearby = rank == first[0] and abs(position - first[1]) == 1
            if (rank == first[0] and (overlap >= 1 or (nearby and related >= 2))) or (
                rank != first[0] and overlap >= 2
            ):
                if quote not in {c[3] for c in chosen} and (
                    sum(len(c[3]) for c in chosen) + len(quote) <= ANSWER_CHARACTERS
                ):
                    eligible.append((candidate, overlap, related, nearby))
        if not eligible:
            break
        best = max(eligible, key=lambda item: (item[1], item[3], item[2], -item[0][0], -item[0][1]))[0]
        chosen.append(best)
        remaining.remove(best)
    return [AnswerClaim(text=c[3], source_id=c[2], quote=c[3]) for c in chosen]


def compact_claims(claims: list[AnswerClaim], policy: QualityPolicy | None = None) -> list[AnswerClaim]:
    policy = policy or QualityPolicy()
    selected = []
    size = 0
    for claim in claims:
        if selected and (size + len(claim.text) > policy.max_characters
                         or any(c.quote == claim.quote for c in selected)):
            continue
        selected.append(claim)
        size += len(claim.text)
        if len(selected) == policy.max_claims:
            break
    return selected


def validate_claims(claims: list[AnswerClaim], sources: dict[str, Source]) -> bool:
    return (
        bool(claims)
        and len(claims) <= 6
        and all(
            c.source_id in sources
            and bool(c.text.strip())
            and bool(c.quote.strip())
            and c.quote in sources[c.source_id].content
            for c in claims
        )
    )


async def select_evidence(question, sources, tenant_id, gateway):
    redacted = await scrub_batch([question, *(source.content for source in sources.values())])
    clean_question = redacted[0]
    clean_sources = {
        key: source.model_copy(update={"content": content})
        for (key, source), content in zip(sources.items(), redacted[1:], strict=True)
    }
    passages = {}
    for source_id, source in clean_sources.items():
        for index, sentence in enumerate(SENTENCE_END.split(source.content), start=1):
            quote = sentence[:600].strip()
            if quote:
                passages[f"{source_id}.{index}"] = AnswerClaim(
                    source_id=source_id, text=quote, quote=quote,
                )
    ids = await gateway.choose(
        tenant_id, clean_question, {key: passage.quote for key, passage in passages.items()},
    )
    if ids is None:
        return extract_claims(clean_question, clean_sources), clean_sources, "extractive"
    return [passages[key] for key in ids], clean_sources, gateway.settings.answer_mode


async def answer(
    question: str, ranked: list[RankedSource], settings: Settings, *,
    tenant_id: UUID | None = None, gateway: ModelGateway | None = None,
) -> Answer:
    selected = [
        item.source for item in ranked
        if item.score >= settings.rerank_min_score and not contains_control_text(item.source.content)
    ][:4]
    if not selected:
        return refusal(settings.answer_mode)
    sources = {f"S{i}": source for i, source in enumerate(selected, start=1)}
    mode = settings.answer_mode
    if settings.hosted_routes:
        if gateway is None or tenant_id is None:
            raise RuntimeError("Hosted selection requires an authenticated tenant and gateway")
        claims, sources, mode = await select_evidence(question, sources, tenant_id, gateway)
    else:
        claims = extract_claims(question, sources)
    policy = QualityPolicy(
        getattr(settings, "quality_max_claims", ANSWER_SENTENCES),
        getattr(settings, "quality_max_characters", ANSWER_CHARACTERS),
    )
    claims = compact_claims(claims, policy)
    if check_claims(claims, sources, policy) is not None:
        return refusal(mode)
    used = {claim.source_id for claim in claims}
    return Answer(
        status="answered",
        mode=mode,
        answer="\n\n".join(f"{c.text} [{c.source_id}]" for c in claims),
        claims=claims,
        sources={key: value for key, value in sources.items() if key in used},
    )
