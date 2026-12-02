"""Builds the audit context for one invoice from the organisation's records.

The pipeline agents are pure functions; everything they need from the database
is loaded here, up front, into plain dicts (see ``app.finance.controls``).

It also loads the agents' long-term memory (app.agents.memory): for each earlier
invoice whether it is trusted, its bank account and unit prices, and the decisions
reviewers made on earlier audits.

Bounds (v1): up to HISTORY_LIMIT earlier invoices from the last HISTORY_DAYS and
up to RECORD_LIMIT purchase orders, receipts and vendors per organisation. These
cover typical SME volumes; larger organisations need indexed lookups instead.
"""
import hashlib
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from app.finance.controls import DEFAULT_SETTINGS
from app.finance.text import normalize_name, normalize_reference
from app.models import (Audit, AuditSettings, AuditStatus, Document, DocumentFingerprint, DocumentStatus,
                        Employee, FxRate, GoodsReceipt, Policy, PurchaseOrder, Review, TaxRule, Vendor)

HISTORY_DAYS = 730
HISTORY_LIMIT = 5000
RECORD_LIMIT = 5000
REVIEW_MEMORY_LIMIT = 2000
_SEVERE = ("high", "critical")


def _severe_codes(findings: dict[str, Any]) -> list[str]:
    return [f.get("code", "") for key in ("math_findings", "control_findings", "investigation_findings")
            for f in findings.get(key) or [] if f.get("severity") in _SEVERE]


def _trusted(findings: dict[str, Any]) -> bool:
    """Memory learns baselines only from clean audits, or ones a reviewer overruled."""
    if (findings.get("review") or {}).get("decision") == "override":
        return True
    return not _severe_codes(findings)
_SETTING_FIELDS = tuple(DEFAULT_SETTINGS)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ensure_fingerprint(db: Session, org_id: str, doc_id: str, data: bytes) -> str:
    """Record the file hash (documents uploaded before fingerprinting get one here)."""
    digest = sha256(data)
    if db.get(DocumentFingerprint, doc_id) is None:
        db.add(DocumentFingerprint(doc_id=doc_id, org_id=org_id, sha256=digest))
        db.flush()
    return digest


def load_settings(db: Session, org_id: str) -> dict[str, Any]:
    row = db.get(AuditSettings, org_id)
    if row is None:
        return dict(DEFAULT_SETTINGS)
    return {field: getattr(row, field) for field in _SETTING_FIELDS}


def _uploaded_before(db: Session, doc_id: str):
    """SQL condition: the document was uploaded before ``doc_id`` (ties broken by id).

    Upload order decides which of two copies is the duplicate, whatever order their
    audits finish in, and re-checking the original never flags it against a later copy."""
    # Compared inside the database (see audit_queue.earlier_audit_waiting for why a
    # timestamp bound from Python misorders rows on SQLite).
    current = aliased(Document)
    uploaded = select(current.created_at).where(current.id == doc_id).scalar_subquery()
    return or_(Document.created_at < uploaded, and_(Document.created_at == uploaded, Document.id < doc_id))


def _history(db: Session, org_id: str, doc_id: str) -> list[dict[str, Any]]:
    since = datetime.now(UTC) - timedelta(days=HISTORY_DAYS)
    rows = db.execute(
        select(Audit).join(Document, Document.id == Audit.doc_id)
        .where(Audit.org_id == org_id, Audit.status == AuditStatus.completed,
               Audit.doc_id != doc_id, Audit.created_at >= since, _uploaded_before(db, doc_id))
        .order_by(Audit.created_at.desc()).limit(HISTORY_LIMIT)
    ).scalars().all()
    deleted = set(db.execute(select(Document.id).where(Document.org_id == org_id,
                                                       Document.status == DocumentStatus.deleted)).scalars())
    latest: dict[str, dict[str, Any]] = {}
    for audit in rows:  # newest first: keep each document's latest audit only
        if audit.doc_id in latest or audit.doc_id in deleted:
            continue
        findings = audit.findings_json or {}
        invoice = findings.get("invoice") or {}
        normalized = findings.get("normalized") or {}
        latest[audit.doc_id] = {
            "audit_id": audit.id, "doc_id": audit.doc_id,
            "vendor": invoice.get("vendor", ""), "invoice_number": invoice.get("invoice_number", ""),
            "invoice_date": normalized.get("invoice_date", ""), "grand_total": invoice.get("grand_total"),
            "currency": invoice.get("currency", ""), "po_number": invoice.get("po_number", ""),
            "subtotal": invoice.get("subtotal"), "discount_amount": invoice.get("discount_amount"),
            # Lines are kept only for invoices against a PO: cumulative matching needs them.
            "line_items": [{k: item.get(k) for k in ("description", "quantity", "unit_price", "line_total")}
                           for item in invoice.get("line_items") or []] if invoice.get("po_number") else [],
            # Memory (investigator): baselines are learned only from trusted invoices.
            "trusted": _trusted(findings),
            "bank_account": invoice.get("bank_account", ""),
            "unit_prices": [{"description": item.get("description"), "unit_price": item.get("unit_price")}
                            for item in invoice.get("line_items") or []],
        }
    return list(latest.values())


def _review_memory(db: Session, org_id: str) -> list[dict[str, Any]]:
    """Reviewer decisions on earlier audits: which vendors had problems confirmed, and
    which kinds of finding reviewers overruled."""
    since = datetime.now(UTC) - timedelta(days=HISTORY_DAYS)
    rows = db.execute(
        select(Review, Audit).join(Audit, Audit.id == Review.audit_id)
        .where(Review.org_id == org_id, Review.status == "decided", Review.created_at >= since)
        .order_by(Review.created_at.desc()).limit(REVIEW_MEMORY_LIMIT)
    ).all()
    memory = []
    for review, audit in rows:
        findings = audit.findings_json or {}
        codes = [f.get("code", "") for key in ("math_findings", "control_findings", "investigation_findings")
                 for f in findings.get(key) or [] if f.get("code")]
        invoice = findings.get("invoice") or {}
        memory.append({"vendor": invoice.get("vendor", ""), "bank_account": invoice.get("bank_account", ""),
                       "decision": review.decision, "codes": codes, "severe": bool(_severe_codes(findings))})
    return memory


def _policy_thresholds(policies: list[Policy]) -> list[float]:
    thresholds = []
    for policy in policies:
        for rule in (policy.rule_json or {}).get("rules", []):
            if rule.get("field") == "grand_total" and rule.get("operator") in ("gt", "gte") and not rule.get("when"):
                try:
                    thresholds.append(float(rule["value"]))
                except (KeyError, TypeError, ValueError):
                    continue
    return thresholds


def build_context(db: Session, org_id: str, doc_id: str, data: bytes,
                  policies: list[Policy], today: date | None = None) -> dict[str, Any]:
    digest = ensure_fingerprint(db, org_id, doc_id, data)
    duplicates = db.execute(
        select(DocumentFingerprint.doc_id).join(Document, Document.id == DocumentFingerprint.doc_id)
        .where(DocumentFingerprint.org_id == org_id, DocumentFingerprint.sha256 == digest,
               DocumentFingerprint.doc_id != doc_id, Document.status != DocumentStatus.deleted,
               _uploaded_before(db, doc_id))
    ).scalars().all()

    vendors = db.execute(select(Vendor).where(Vendor.org_id == org_id).limit(RECORD_LIMIT)).scalars().all()
    employees = db.execute(select(Employee).where(Employee.org_id == org_id).limit(RECORD_LIMIT)).scalars().all()
    pos = db.execute(select(PurchaseOrder).where(PurchaseOrder.org_id == org_id)
                     .order_by(PurchaseOrder.created_at.desc()).limit(RECORD_LIMIT)).scalars().all()
    receipts = db.execute(select(GoodsReceipt).where(GoodsReceipt.org_id == org_id)
                          .limit(RECORD_LIMIT)).scalars().all()
    rules = db.execute(select(TaxRule).where(TaxRule.org_id == org_id)).scalars().all()
    rates = db.execute(select(FxRate).where(FxRate.org_id == org_id)
                       .order_by(FxRate.rate_date.asc(), FxRate.created_at.asc())).scalars().all()

    receipts_by_po: dict[str, list[dict]] = {}
    for r in receipts:
        receipts_by_po.setdefault(normalize_reference(r.po_number), []).append(
            {"receipt_number": r.receipt_number, "received_date": r.received_date, "lines": r.lines or []})
    po_map: dict[str, dict] = {}
    for po in pos:  # newest first; the first PO with a number wins
        po_map.setdefault(normalize_reference(po.po_number), {
            "po_number": po.po_number, "vendor_name": po.vendor_name, "currency": po.currency,
            "order_date": po.order_date, "lines": po.lines or [], "status": po.status})

    return {
        "today": (today or date.today()).isoformat(),
        "settings": load_settings(db, org_id),
        "vendors": [{"name": v.name, "normalized_name": v.normalized_name or normalize_name(v.name),
                     "tax_id": v.tax_id, "bank_account": v.bank_account, "country": v.country,
                     "currency": v.currency, "status": v.status} for v in vendors],
        "employees": [{"name": e.name, "employee_code": e.employee_code, "tax_id": e.tax_id,
                       "bank_account": e.bank_account, "active": e.active} for e in employees],
        "history": _history(db, org_id, doc_id),
        "review_memory": _review_memory(db, org_id),
        "file_duplicates": list(duplicates),
        "purchase_orders": po_map,
        "receipts": receipts_by_po,
        "tax_rules": [{"jurisdiction": r.jurisdiction, "category": r.category, "rate": r.rate,
                       "treatment": r.treatment or "standard", "effective_from": r.effective_from, "effective_to": r.effective_to} for r in rules],
        "fx_rates": {r.currency.upper(): r.rate for r in rates},  # latest rate per currency wins
        "policy_thresholds": _policy_thresholds(policies),
    }
