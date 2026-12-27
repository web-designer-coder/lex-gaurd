"""Deterministic quality checks for extractive answers."""

from dataclasses import dataclass

from app.knowledge.contracts import AnswerClaim, Source


@dataclass(frozen=True)
class QualityPolicy:
    max_claims: int = 3
    max_characters: int = 900

    def __post_init__(self):
        if not 1 <= self.max_claims <= 3 or not 1 <= self.max_characters <= 900:
            raise ValueError("Invalid answer quality limits")


def check_claims(
    claims: list[AnswerClaim], sources: dict[str, Source], policy: QualityPolicy,
) -> str | None:
    """Return the first failed quality rule, or None when the answer is supported."""
    if not claims:
        return "empty_claims"
    if len(claims) > policy.max_claims:
        return "claim_limit"
    if sum(len(claim.text) for claim in claims) > policy.max_characters:
        return "character_limit"
    seen = set()
    for claim in claims:
        source = sources.get(claim.source_id)
        if source is None:
            return "missing_source"
        if not claim.quote.strip() or claim.quote not in source.content:
            return "unsupported_quote"
        if claim.text != claim.quote:
            return "claim_quote_mismatch"
        if claim.quote in seen:
            return "duplicate_claim"
        seen.add(claim.quote)
    return None
