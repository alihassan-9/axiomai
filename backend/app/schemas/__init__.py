"""Pydantic request/response schemas for all API modules."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# ---------------------------------------------------------------- auth


class RegisterRequest(BaseModel):
    organisation_name: str = Field(min_length=2, max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    # Capped like the sign-up limit: an unbounded value would make each attempt hash megabytes.
    password: str = Field(max_length=128)


class TokenPair(BaseModel):
    """A signed-in session, or (mfa_required) the second step of a two-factor sign-in:
    then both tokens are empty and mfa_token is exchanged at /auth/2fa/verify."""
    access_token: str = ""
    refresh_token: str = ""
    token_type: str = "bearer"
    password_change_required: bool = False
    mfa_required: bool = False
    mfa_token: str = ""


class MfaVerifyRequest(BaseModel):
    mfa_token: str = Field(max_length=2048)
    code: str = Field(min_length=6, max_length=20)  # 6-digit app code or a recovery code


class TwoFactorSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class TwoFactorCode(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class TwoFactorDisable(BaseModel):
    password: str = Field(max_length=128)
    code: str = Field(min_length=6, max_length=20)


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(max_length=2048)
    password: str = Field(min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=2048)


class OAuthRequest(BaseModel):
    """A Supabase access token, exchanged for an app token pair."""
    access_token: str = Field(max_length=8192)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool = False
    totp_enabled: bool = False
    # Set only when the request changed the password: other sessions were signed out,
    # and this is the caller's new session.
    tokens: TokenPair | None = None
    created_at: datetime


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    current_password: str | None = Field(default=None, max_length=128)  # required to set a new password


# ---------------------------------------------------------------- documents


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    type: str
    filename: str
    content_type: str
    size_bytes: int
    status: str
    error: str | None = None
    created_at: datetime
    recovery_status: str = ""
    recovered_amount: float = 0.0
    recovery_note: str = ""
    recovery_updated_at: datetime | None = None


class RecoveryIn(BaseModel):
    """What happened to an overcharge: claimed from the supplier, recovered, or written off."""
    status: Literal["", "claimed", "recovered", "written_off"]
    amount: float = Field(default=0.0, ge=0, le=1e12, allow_inf_nan=False)
    note: str = Field(default="", max_length=1000)


class ExtractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    doc_id: str
    raw_json: dict[str, Any]
    confidence: float
    method: str
    created_at: datetime


# ---------------------------------------------------------------- audit


class AuditRunRequest(BaseModel):
    doc_id: str


class ViolationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    rule_id: str | None
    category: str
    severity: str
    explanation: str
    detail_json: dict[str, Any]


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    doc_id: str
    status: str
    findings_json: dict[str, Any]
    narrative: str
    savings_amount: float
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class AuditDetailOut(AuditOut):
    violations: list[ViolationOut] = []


class PageMeta(BaseModel):
    total: int
    page: int
    page_size: int


class AuditListOut(BaseModel):
    items: list[AuditOut]
    meta: PageMeta


# ---------------------------------------------------------------- compliance


class PolicyRule(BaseModel):
    """Structured compliance rule evaluated deterministically by the Policy agent.

    field: extraction field path, e.g. "grand_total", "line_items[].category"
    operator: comparison applied against `value`
    """
    field: str
    operator: Literal["lt", "lte", "gt", "gte", "eq", "neq", "in", "not_in", "contains"]
    value: Any
    when: dict[str, Any] | None = None  # optional condition, e.g. {"category": "Software"}
    severity: Literal["info", "low", "medium", "high", "critical"] = "medium"
    message: str = ""


class PolicyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    description: str = ""
    rules: list[PolicyRule] = []
    is_active: bool = True


class PolicyUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    rules: list[PolicyRule] | None = None
    is_active: bool | None = None


class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str
    rule_json: dict[str, Any]
    source_doc_id: str | None
    is_active: bool
    created_at: datetime


class ComplianceCheckRequest(BaseModel):
    invoice: dict[str, Any]  # structured invoice JSON (same schema the Extraction agent emits)


class ComplianceCheckResult(BaseModel):
    passed: bool
    violations: list[dict[str, Any]]


# ---------------------------------------------------------------- reports


class SummaryReport(BaseModel):
    total_audits: int
    completed_audits: int
    failed_audits: int
    total_violations: int
    compliance_score: float  # 0-100
    total_savings: float
    documents_processed: int
    # Money recovery funnel (latest audit of each invoice): found -> claimed -> recovered
    claimed_amount: float = 0.0
    claimed_invoices: int = 0
    recovered_amount: float = 0.0
    recovered_invoices: int = 0
    written_off_amount: float = 0.0
    open_amount: float = 0.0  # found, no action recorded yet
    plan_tier: str = ""


class TrendPoint(BaseModel):
    date: str
    audits: int
    violations: int
    savings: float


# ---------------------------------------------------------------- admin


class InviteRequest(BaseModel):
    email: EmailStr
    full_name: str = ""
    role: Literal["admin", "analyst", "viewer"] = "analyst"


class InviteOut(BaseModel):
    email: EmailStr
    temporary_password: str
    role: str


class RoleUpdateRequest(BaseModel):
    role: Literal["admin", "analyst", "viewer"]


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: str | None
    action: str
    entity: str
    entity_id: str
    ip_address: str
    detail: dict[str, Any]
    timestamp: datetime
    seq: int | None = None
    prev_hash: str = ""
    entry_hash: str = ""


class AuditChainBreak(BaseModel):
    seq: int
    entry_id: str | None
    reason: str


class AuditChainOut(BaseModel):
    valid: bool
    entries_checked: int
    legacy_unchained: int
    head_seq: int
    first_break: AuditChainBreak | None


class UsageOut(BaseModel):
    documents_uploaded: int
    audits_run: int
    storage_bytes: int
    plan_tier: str  # the plan whose limits apply now (an ended trial shows "free")
    plan_name: str = ""
    trial_ends_at: str | None = None
    invoices_this_month: int = 0
    invoice_limit: int | None = None
    seats_used: int = 0
    seat_limit: int | None = None
    require_2fa: bool = False
    billing_status: str = ""  # Paddle subscription status, "" when billed manually


class BillingConfigOut(BaseModel):
    enabled: bool
    environment: str = "sandbox"
    client_token: str = ""
    prices: dict[str, str] = {}  # plan -> Paddle price ID


class SecuritySettingsIn(BaseModel):
    require_2fa: bool


class WorkspaceDeleteRequest(BaseModel):
    organisation_name: str = Field(max_length=255)
    password: str = Field(max_length=128)
    code: str | None = Field(default=None, max_length=20)


class InboundEmailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    sender: str
    subject: str
    status: str
    accepted: int
    rejected: list[dict[str, str]]
    audit_ids: list[str]
    created_at: datetime


class EmailIntakeOut(BaseModel):
    enabled: bool
    address: str  # empty when email intake is not configured on this server
    recent: list[InboundEmailOut]


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[Literal["invoices:write", "records:write", "audits:read"]] = Field(min_length=1, max_length=3)


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreated(ApiKeyOut):
    key: str  # shown once; only its hash is stored
