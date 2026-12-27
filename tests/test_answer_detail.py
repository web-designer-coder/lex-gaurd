from uuid import uuid4

from app.knowledge.answers import compact_claims, extract_claims
from app.knowledge.contracts import AnswerClaim, Source


def source(content, key="policy"):
    return Source(chunk_id=uuid4(), tenant_id=uuid4(), title=key, external_key=key,
                  version=1, position=0, content=content)


def test_adds_related_detail_with_citations():
    policy = source("For damaged goods, support agents must record the order number and request "
                    "photographs of the damage. The support team can open a replacement ticket "
                    "after reviewing the photographs. Escalate large refunds to a billing lead.")
    claims = extract_claims("What evidence should I collect for damaged goods?", {"S1": policy})
    assert len(claims) == 2
    assert "order number" in claims[0].text and "photographs" in claims[0].text
    assert "replacement ticket" in claims[1].text
    assert all(c.source_id == "S1" and c.quote in policy.content for c in claims)


def test_does_not_fill_with_unrelated_sentences():
    policy = source("Customers can request a refund within 30 days of delivery. "
                    "The office cafeteria closes at noon.")
    claims = extract_claims("How long is the refund window?", {"S1": policy})
    assert len(claims) == 1


def test_compacts_hosted_selections_and_removes_duplicates():
    claims = [AnswerClaim(text=f"Sentence {i}.", quote=f"Sentence {i}.", source_id="S1")
              for i in (1, 1, 2, 3, 4)]
    assert [c.text for c in compact_claims(claims)] == ["Sentence 1.", "Sentence 2.", "Sentence 3."]


def test_reopened_question_selects_reopen_condition_first():
    policy = source("Support agents should mark a ticket urgent when a customer cannot access "
                    "their account. A ticket can be resolved after the customer confirms the "
                    "issue is fixed. Reopen a resolved ticket if the same issue returns.")
    claims = extract_claims("When should a support ticket be reopened?", {"S1": policy})
    assert claims[0].text == "Reopen a resolved ticket if the same issue returns."
    assert all(c.quote in policy.content for c in claims)
