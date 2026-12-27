from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DocumentInput(BaseModel):
    external_key: str = Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_.-]+$")
    title: str = Field(min_length=1, max_length=240)
    version: int = Field(ge=1)
    sensitivity_label: Literal["internal", "restricted"] = "internal"
    tenant_wide: bool = False
    allowed_roles: list[str] = Field(default_factory=list, max_length=50)
    allowed_groups: list[str] = Field(default_factory=list, max_length=50)
    content: str = Field(min_length=1, max_length=250_000)

    @model_validator(mode="after")
    def validate_acl(self):
        for values in (self.allowed_roles, self.allowed_groups):
            if any(not item.strip() or len(item) > 100 for item in values):
                raise ValueError("ACL entries must contain 1 to 100 characters")
        if self.sensitivity_label == "restricted" and self.tenant_wide:
            raise ValueError("Restricted documents cannot be tenant-wide")
        if not self.tenant_wide and not (self.allowed_roles or self.allowed_groups):
            raise ValueError("Provide roles, groups, or explicit tenant-wide access")
        if self.tenant_wide and (self.allowed_roles or self.allowed_groups):
            raise ValueError("Tenant-wide documents cannot also specify roles or groups")
        return self


class DocumentReceipt(BaseModel):
    id: UUID
    external_key: str
    version: int
    chunks: int
    unchanged: bool


class QueryInput(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


class Source(BaseModel):
    chunk_id: UUID
    tenant_id: UUID
    title: str
    external_key: str
    version: int
    position: int
    content: str


class AnswerClaim(BaseModel):
    text: str
    source_id: str
    quote: str


class EvidenceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    passage_ids: list[str]


class Answer(BaseModel):
    status: Literal["answered", "insufficient_authorized_evidence"]
    answer: str
    mode: Literal["extractive", "openai", "gateway"]
    claims: list[AnswerClaim] = Field(default_factory=list)
    sources: dict[str, Source] = Field(default_factory=dict)
