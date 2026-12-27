from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class CreateWorkspaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    tenant: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80,
                                            pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=320,
                                           pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    password: str = Field(min_length=12, max_length=1024, repr=False)


class LoginRequest(BaseModel):
    tenant: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class Principal(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    email: str
    display_name: str
    roles: list[str]
    groups: list[str]


class TenantOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str


class Workspace(BaseModel):
    user: Principal
    tenant: TenantOption
