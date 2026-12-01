from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    status: str
    plan: str
    files_retention_days: int
    outputs_retention_days: int
    logs_retention_days: int
    monthly_run_limit: int


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=2, max_length=200)


class RegisterResponse(TokenResponse):
    user: UserOut
    organization: OrganizationOut


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=500)


class MembershipOut(BaseModel):
    organization: OrganizationOut
    role: str


class MemberOut(BaseModel):
    user_id: UUID
    email: EmailStr
    full_name: str
    role: str


class MemberWrite(BaseModel):
    email: EmailStr
    role: str


class RoleWrite(BaseModel):
    role: str


class RetentionWrite(BaseModel):
    files_retention_days: int = Field(ge=1, le=3650)
    outputs_retention_days: int = Field(ge=1, le=3650)
    logs_retention_days: int = Field(ge=1, le=3650)


class WorkflowWrite(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    definition: dict


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    definition: dict | None = None


class WorkflowOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: str
    draft_definition: dict
    current_version: int | None
    has_unpublished_changes: bool
    webhook_hint: str | None
    created_at: datetime
    updated_at: datetime


class EnableResponse(BaseModel):
    status: str
    current_version: int
    webhook_secret: str | None = None
    webhook_hint: str | None = None


class RunCreate(BaseModel):
    payload: dict = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=200)

    @field_validator("idempotency_key")
    @classmethod
    def blank_key(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value


class StepRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_key: str
    status: str
    attempt: int
    output: dict | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    title: str
    details: str | None
    note: str | None
    decided_by_user_id: UUID | None
    created_at: datetime
    decided_at: datetime | None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: UUID
    status: str
    outcome: str | None
    trigger_type: str
    context: dict
    error_message: str | None
    initiated_by_user_id: UUID | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RunDetail(RunOut):
    steps: list[StepRunOut]
    approvals: list[ApprovalOut]


class DecisionWrite(BaseModel):
    decision: str
    note: str | None = Field(default=None, max_length=2000)


class ConnectionCreate(BaseModel):
    provider: str
    display_name: str = Field(min_length=1, max_length=200)
    api_key: str = Field(min_length=8, max_length=512)
    base_url: str | None = None


class PromptWrite(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)


class ConnectionOut(BaseModel):
    id: UUID
    provider: str
    display_name: str
    status: str
    external_account_id: str | None
    account_label: str | None
    hint: str | None
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    content_type: str
    size_bytes: int
    status: str
    extracted_char_count: int
    error_message: str | None
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    details: dict
    ip_address: str | None
    created_at: datetime


class Page(BaseModel):
    items: list
    total: int
