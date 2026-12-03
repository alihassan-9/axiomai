"""SQLAlchemy ORM models: 8 core multi-tenant tables.

Every tenant-owned table carries an indexed `org_id` foreign key; all queries
must scope on it (enforced in the service layer via CurrentUser deps).
"""
import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (JSON, Boolean, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, false, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedJSON, EncryptedText
from app.core.database import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


class UserRole(str, enum.Enum):
    admin = "admin"
    analyst = "analyst"
    viewer = "viewer"


class DocumentType(str, enum.Enum):
    invoice = "invoice"
    policy = "policy"


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    processing = "processing"
    extracted = "extracted"
    indexed = "indexed"
    failed = "failed"
    deleted = "deleted"


class AuditStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


class Severity(str, enum.Enum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Plan and limits (app.core.plans). A lapsed trial falls back to the free plan;
    # data stays readable, only new audits and seats are limited.
    plan_tier: Mapped[str] = mapped_column(String(50), default="trial")
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When set, every member must turn on two-factor sign-in before using the workspace.
    require_2fa: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Secret part of the workspace's invoice forwarding address (see app/services/email_intake.py).
    # Anyone who knows the address can send invoices in, so it is random and can be rotated.
    inbound_token: Mapped[str | None] = mapped_column(String(32), unique=True, index=True, nullable=True)
    # Online payments (app/services/billing.py): the Paddle subscription that sets the plan,
    # its last known status, and when Paddle reported it (older, replayed events are ignored).
    billing_subscription_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    billing_status: Mapped[str] = mapped_column(String(32), default="", server_default="")
    billing_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    users: Mapped[list["User"]] = relationship(back_populates="organisation")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.analyst)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set for invited users (temporary password): every endpoint except changing the
    # password, reading the profile and logging out answers 403 until it is changed.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Two-factor sign-in (app.core.totp). The secret is encrypted at rest, recovery codes
    # are stored as SHA-256 hashes, and totp_last_step stops a code being used twice.
    totp_secret: Mapped[str] = mapped_column(EncryptedText, default="", server_default="")
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    totp_last_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    recovery_codes: Mapped[list] = mapped_column(EncryptedJSON, default=list, server_default="[]")
    # Carried in every token; bumped on password change or reset, which signs the user
    # out everywhere (a stolen refresh token stops working at once).
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    organisation: Mapped[Organisation] = relationship(back_populates="users")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    # None when the document arrived by email: no user uploaded it, so none is credited.
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    type: Mapped[DocumentType] = mapped_column(Enum(DocumentType), nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    s3_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(Enum(DocumentStatus), default=DocumentStatus.uploaded)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What happened to the money Axiom found on this invoice (kept per document, so it
    # survives re-checks): "" (not started) | claimed | recovered | written_off.
    recovery_status: Mapped[str] = mapped_column(String(20), default="", server_default="")
    recovered_amount: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    recovery_note: Mapped[str] = mapped_column(EncryptedText, default="", server_default="")  # encrypted at rest
    recovery_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set in Python with microseconds as well as by the database: upload order decides
    # which of two copies is the duplicate, and SQLite's default has one-second resolution.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())


class Extraction(Base):
    __tablename__ = "extractions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    doc_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True, nullable=False)
    raw_json: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)  # encrypted at rest
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    method: Mapped[str] = mapped_column(String(50), default="deterministic")  # deterministic | llm | hybrid
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Audit(Base):
    __tablename__ = "audits"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    doc_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True, nullable=False)
    triggered_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)  # None: email intake
    status: Mapped[AuditStatus] = mapped_column(Enum(AuditStatus), default=AuditStatus.pending)
    findings_json: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)  # encrypted at rest
    narrative: Mapped[str] = mapped_column(Text, default="")
    savings_amount: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Request order decides queue order (app/services/audit_queue.py); see Document.created_at.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())

    violations: Mapped[list["Violation"]] = relationship(back_populates="audit")


class Violation(Base):
    __tablename__ = "violations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    audit_id: Mapped[str] = mapped_column(ForeignKey("audits.id"), index=True, nullable=False)
    rule_id: Mapped[str | None] = mapped_column(ForeignKey("policies.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(100), default="math")  # math | policy | duplicate | structure
    severity: Mapped[Severity] = mapped_column(Enum(Severity), default=Severity.medium)
    # Encrypted at rest: explanations quote amounts, vendors and bank account numbers.
    explanation: Mapped[str] = mapped_column(EncryptedText, default="")
    detail_json: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    audit: Mapped[Audit] = relationship(back_populates="violations")


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    rule_json: Mapped[dict] = mapped_column(JSON, default=dict)
    source_doc_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_org_seq", "org_id", "seq"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity: Mapped[str] = mapped_column(String(100), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    # Encrypted at rest (vendor and employee changes log bank details). The chain hash
    # is computed over the decrypted value, so verification is unaffected.
    detail: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    # Tamper evidence (app.services.audit_trail): entries of one organisation form a
    # chain; entry_hash = HMAC(key, seq, prev_hash, every field above). Rows written
    # before the chain existed have seq NULL and are reported as unchained.
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    entry_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")


class AuditChainHead(Base):
    """Latest link of each organisation's audit log chain ("_system" for entries
    without an organisation). Updating this row first serialises writers, so two
    requests can never both extend the chain from the same entry."""
    __tablename__ = "audit_chain_heads"

    chain: Mapped[str] = mapped_column(String(32), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)


# --------------------------------------------------------------------------- #
# Finance controls (added tables only; no existing table is altered)
# --------------------------------------------------------------------------- #
class AuditSettings(Base):
    """Per-organisation audit configuration: jurisdiction, materiality, thresholds."""
    __tablename__ = "audit_settings"

    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), primary_key=True)
    jurisdiction: Mapped[str] = mapped_column(String(10), default="")  # ISO country, e.g. "PK", "GB"
    base_currency: Mapped[str] = mapped_column(String(3), default="USD")
    date_order: Mapped[str] = mapped_column(String(3), default="DMY")  # for ambiguous 03/04/2026
    materiality_amount: Mapped[float] = mapped_column(Float, default=100.0)  # in base currency
    approval_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    po_required_above: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_tolerance_pct: Mapped[float] = mapped_column(Float, default=0.0)
    duplicate_window_days: Mapped[int] = mapped_column(Integer, default=90)
    review_risk_score: Mapped[int] = mapped_column(Integer, default=40)  # route to review at/above
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class Vendor(Base):
    """Vendor master data."""
    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    tax_id: Mapped[str] = mapped_column(EncryptedText, default="")  # encrypted at rest
    bank_account: Mapped[str] = mapped_column(EncryptedText, default="")  # encrypted at rest
    country: Mapped[str] = mapped_column(String(10), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    status: Mapped[str] = mapped_column(String(20), default="approved")  # approved | pending | blocked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Employee(Base):
    """Staff register for the conflict-of-interest check: a vendor paid into an
    employee's bank account, or sharing their tax ID or name, is the classic
    fake-vendor and kickback route. Personal identifiers are encrypted at rest."""
    __tablename__ = "employees"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    employee_code: Mapped[str] = mapped_column(String(64), default="")
    tax_id: Mapped[str] = mapped_column(EncryptedText, default="")  # national / tax ID, encrypted at rest
    bank_account: Mapped[str] = mapped_column(EncryptedText, default="")  # salary account, encrypted at rest
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    po_number: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(255), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    order_date: Mapped[str] = mapped_column(String(10), default="")  # ISO date
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{description, quantity, unit_price}]
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | closed | cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    po_number: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    receipt_number: Mapped[str] = mapped_column(String(64), default="")
    received_date: Mapped[str] = mapped_column(String(10), default="")
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{description, quantity}]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaxRule(Base):
    """Allowed tax rate for a jurisdiction and (optionally) a line category."""
    __tablename__ = "tax_rules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(10), nullable=False)
    category: Mapped[str] = mapped_column(String(100), default="*")  # "*" = any category
    rate: Mapped[float] = mapped_column(Float, nullable=False)  # decimal fraction, 0.18 = 18%
    # standard | exempt | zero_rated (rate 0) | reverse_charge (buyer self-accounts at rate)
    treatment: Mapped[str] = mapped_column(String(20), default="standard", server_default="standard")
    name: Mapped[str] = mapped_column(String(255), default="")
    effective_from: Mapped[str] = mapped_column(String(10), default="")  # ISO date, "" = always
    effective_to: Mapped[str] = mapped_column(String(10), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FxRate(Base):
    """Manually maintained rate: 1 unit of currency = rate units of the base currency."""
    __tablename__ = "fx_rates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    rate_date: Mapped[str] = mapped_column(String(10), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentFingerprint(Base):
    """SHA-256 of an uploaded file, for exact duplicate detection."""
    __tablename__ = "document_fingerprints"

    doc_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Review(Base):
    """Human review of an audit that needs judgement."""
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    audit_id: Mapped[str] = mapped_column(ForeignKey("audits.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | decided
    reasons: Mapped[list] = mapped_column(EncryptedJSON, default=list)  # encrypted at rest
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    decision: Mapped[str] = mapped_column(String(30), default="")  # confirm | accept_correction | override
    notes: Mapped[str] = mapped_column(EncryptedText, default="")  # encrypted at rest
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Account(Base):
    """Chart of accounts entry."""
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # asset|liability|equity|revenue|expense
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    entry_number: Mapped[str] = mapped_column(String(64), default="")
    entry_date: Mapped[str] = mapped_column(String(10), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{account, debit, credit, memo}]
    source_audit_id: Mapped[str | None] = mapped_column(ForeignKey("audits.id"), nullable=True)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    valid: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Reconciliation(Base):
    __tablename__ = "reconciliations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="")
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InboundEmail(Base):
    """One email received on a workspace's forwarding address, and what happened to it.

    (org_id, message_id) is unique so a webhook retry for the same email is a no-op."""
    __tablename__ = "inbound_emails"
    __table_args__ = (UniqueConstraint("org_id", "message_id", name="uq_inbound_emails_org_message"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    sender: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="processed")  # processed | no_invoices
    accepted: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[list] = mapped_column(JSON, default=list)  # [{name, reason}]
    audit_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    """A workspace API key for systems (Zapier, Make, n8n, scripts), not people.

    Only a SHA-256 hash of the key is stored; the key itself is shown once, at creation.
    ``prefix`` (the first part, e.g. ``axk_1a2b3c4d``) finds the row and is safe to show."""
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    prefix: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Integration(Base):
    """A connection to the workspace's accounting system (Odoo, Zoho Books), set up by its
    admin with their own credentials. The credentials are encrypted at rest and never
    returned by the API."""
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("org_id", "provider", name="uq_integrations_org_provider"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    config: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)  # encrypted at rest
    status: Mapped[str] = mapped_column(String(20), default="connected")  # connected | error
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[dict] = mapped_column(JSON, default=dict)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
