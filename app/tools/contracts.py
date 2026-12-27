from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.refund_policies import MAX_REFUND_PAISE

Reference = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
Key = Annotated[str, Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
TicketStatus = Literal["open", "in_progress", "resolved"]
RefundReason = Literal["damaged", "late", "duplicate", "other"]
SearchQuery = Annotated[str, Field(min_length=1, max_length=100)]
ResultLimit = Annotated[int, Field(ge=1, le=50)]
AmountPaise = Annotated[int, Field(gt=0, le=MAX_REFUND_PAISE)]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class GetOrder(Arguments):
    reference: Reference


class SearchTickets(Arguments):
    query: SearchQuery
    limit: ResultLimit = 20


class GetRefundPolicy(Arguments):
    pass


class DraftRefund(Arguments):
    order_reference: Reference
    amount_paise: AmountPaise
    reason: RefundReason
    idempotency_key: Key


class UpdateTicket(Arguments):
    reference: Reference
    status: TicketStatus
    idempotency_key: Key


class InvokeRequest(Arguments):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    arguments: dict
