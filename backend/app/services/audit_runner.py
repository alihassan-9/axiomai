"""Executes an audit end-to-end: load document, run agent pipeline, persist results.

Runs inside the Celery worker (sync SQLAlchemy session), kept separate from
the async API layer on purpose.
"""
from datetime import UTC, datetime

import structlog
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.orchestrator import run_pipeline, run_stage
from app.agents.state import AuditState
from app.ai import pdf_text
from app.core.config import settings
from app.models import (Audit, AuditStatus, Document, DocumentStatus, Extraction, Policy, Review, Severity,
                        Violation)
from app.services.audit_context import build_context
from app.services.audit_queue import org_turn
from app.services.storage import storage

log = structlog.get_logger(__name__)

_engine = create_engine(settings.database_sync_url, pool_pre_ping=True)
SyncSession = sessionmaker(bind=_engine)

_SEVERITIES = {s.value for s in Severity}


def execute_audit(audit_id: str) -> None:
    with SyncSession() as db:
        audit = db.get(Audit, audit_id)
        if audit is None:
            log.error("audit_not_found", audit_id=audit_id)
            return
        if audit.status == AuditStatus.completed:
            # Celery uses late acks, so a task can be delivered again after it already
            # committed. Re-running would append duplicate extraction/violation rows.
            log.warning("audit_already_completed_skipping", audit_id=audit_id)
            return
        document = db.get(Document, audit.doc_id)
        try:
            # Reading the document (OCR and AI extraction, the slow part) does not depend
            # on any other invoice, so it runs before taking a turn: a batch of uploads is
            # read in parallel and only the comparison with earlier invoices is serialised.
            state = _prepare(db, audit, document)
        except Exception as exc:
            _fail(db, audit, exc)
            return
        # One audit at a time per organisation, in request order, so each audit sees
        # every invoice requested before it (see audit_queue).
        finished = False
        with org_turn(db, audit):
            db.refresh(audit)
            if audit.status == AuditStatus.completed:
                return
            try:
                audit.status = AuditStatus.running
                audit.started_at = datetime.now(UTC)
                db.commit()
                _finish(db, audit, document, state)
                finished = True
            except Exception as exc:
                _fail(db, audit, exc)
        if finished:
            _write_summary(db, audit)


def _fail(db: Session, audit: Audit, exc: Exception) -> None:
    log.exception("audit_failed", audit_id=audit.id)
    db.rollback()
    audit.status = AuditStatus.failed
    audit.error = str(exc)[:2000]
    audit.completed_at = datetime.now(UTC)
    db.commit()


def _write_summary(db: Session, audit: Audit) -> None:
    """The optional AI wording of the report, written after the slot is released.
    The audit is already complete; a failure here leaves the verified template."""
    from app.agents.report import summarise
    try:
        summary, status = summarise(audit.narrative or "")
        findings = dict(audit.findings_json or {})
        findings["llm_summary"], findings["llm_summary_status"] = summary, status
        audit.findings_json = findings
        db.commit()
    except Exception as exc:  # noqa: BLE001 - the summary is optional; the verified report stands
        db.rollback()
        log.warning("llm_summary_failed", audit_id=audit.id, error=str(exc))


def recover_interrupted() -> int:
    """Re-run audits left pending or running when the process stopped.

    With inline execution an audit lives in the web process; a restart mid-audit
    would otherwise leave it showing "Checking" forever. Results are written in one
    commit at the end, so re-running an interrupted audit cannot duplicate rows."""
    with SyncSession() as db:
        ids = db.execute(select(Audit.id).where(Audit.status.in_((AuditStatus.pending, AuditStatus.running)))
                         .order_by(Audit.created_at)).scalars().all()
        for audit in db.execute(select(Audit).where(Audit.id.in_(ids))).scalars():
            audit.status = AuditStatus.pending
            audit.started_at = None
        db.commit()
    for audit_id in ids:
        execute_audit(audit_id)
    if ids:
        log.info("interrupted_audits_recovered", count=len(ids))
    return len(ids)


def _prepare(db: Session, audit: Audit, document: Document) -> AuditState:
    """Everything that does not depend on other invoices: load, read and extract."""
    pdf_bytes = storage.download(document.s3_key)
    raw_text, _ = pdf_text.extract_text(pdf_bytes, document.content_type)
    state: AuditState = {
        "audit_id": audit.id,
        "org_id": audit.org_id,
        "doc_id": document.id,
        "raw_text": raw_text,
        "pdf_bytes": pdf_bytes,
        "content_type": document.content_type,
        "retries": 0,
        "defer_summary": True,
    }
    state = run_stage("extraction", state)
    db.rollback()  # end the read transaction before waiting for a turn (see audit_queue)
    return state


def _finish(db: Session, audit: Audit, document: Document, state: AuditState) -> None:
    """Inside the organisation's turn: compare with earlier invoices, check, persist."""
    policies = db.execute(
        select(Policy).where(Policy.org_id == audit.org_id, Policy.is_active.is_(True))
    ).scalars().all()
    state["policies"] = [{"id": p.id, "name": p.name, "rule_json": p.rule_json} for p in policies]
    state["context"] = build_context(db, audit.org_id, document.id, state["pdf_bytes"], list(policies))
    final = run_pipeline(state)

    if final.get("error"):
        raise RuntimeError(final["error"])
    persist_result(db, audit, document, final)


def persist_result(db: Session, audit: Audit, document: Document, final: dict) -> None:
    """Write a finished pipeline result: extraction, one violation per finding, the audit
    record, and a review-queue entry when the audit needs human judgement."""

    db.add(Extraction(
        org_id=audit.org_id, doc_id=document.id, raw_json=final.get("invoice", {}),
        confidence=final.get("extraction_confidence", 0.0),
        method=final.get("extraction_method", "deterministic"),
    ))
    document.status = DocumentStatus.extracted

    for f in (final.get("math_findings", []) + final.get("control_findings", [])
              + final.get("investigation_findings", [])):
        db.add(Violation(
            org_id=audit.org_id, audit_id=audit.id, category=f.get("category", "math"),
            severity=Severity(f.get("severity", "high") if f.get("severity") in _SEVERITIES else "high"),
            explanation=f.get("formula", f.get("citation", "")), detail_json=f,
        ))
    for f in final.get("policy_findings", []):
        db.add(Violation(
            org_id=audit.org_id, audit_id=audit.id,
            rule_id=f.get("policy_id"), category="policy",
            severity=Severity(f.get("severity", "medium") if f.get("severity") in _SEVERITIES else "medium"),
            explanation=f.get("message", ""), detail_json=f,
        ))

    audit.findings_json = {
        "invoice": final.get("invoice", {}),
        "math_findings": final.get("math_findings", []),
        "policy_findings": final.get("policy_findings", []),
        "math_passed": final.get("math_passed", False),
        "verification_status": final.get("verification_status", "incomplete"),
        "corrected": final.get("corrected", False),
        "proposed_correction": final.get("proposed_correction"),
        "review_required": final.get("review_required", False),
        "review_reasons": final.get("review_reasons", []),
        "rag_unverified": final.get("rag_unverified", []),
        "llm_summary": final.get("llm_summary", ""),
        "llm_summary_status": final.get("llm_summary_status", "unavailable"),
        "orchestration": final.get("orchestration", {}),
        "extraction_method": final.get("extraction_method", ""),
        "extraction_confidence": final.get("extraction_confidence", 0.0),
        "math_status": final.get("math_status", ""),
        "control_findings": final.get("control_findings", []),
        "investigation_findings": final.get("investigation_findings", []),
        "investigation": final.get("investigation"),
        "scope": final.get("scope", []),
        "normalized": final.get("normalized", {}),
        "matched_vendor": final.get("matched_vendor", ""),
        "po_overcharge": final.get("po_overcharge", 0.0),
        "exempt_categories": final.get("exempt_categories", []),
        "risk": final.get("risk", {}),
    }
    audit.narrative = final.get("narrative", "")
    audit.savings_amount = final.get("savings_amount", 0.0)
    audit.status = AuditStatus.completed
    audit.completed_at = datetime.now(UTC)

    # Earlier open reviews of this document are superseded by the new audit.
    older = db.execute(select(Review).join(Audit, Audit.id == Review.audit_id).where(
        Review.org_id == audit.org_id, Review.status == "pending", Audit.doc_id == document.id,
        Review.audit_id != audit.id)).scalars().all()
    for review in older:
        review.status = "superseded"
    if final.get("review_required"):
        db.add(Review(org_id=audit.org_id, audit_id=audit.id, status="pending",
                      reasons=final.get("review_reasons", []),
                      risk_score=int((final.get("risk") or {}).get("score", 0))))
    db.commit()


def index_policy_document(doc_id: str) -> None:
    """Extract text from a policy PDF and add it to the org's FAISS index."""
    from app.ai.vector_store import OrgVectorStore

    with SyncSession() as db:
        document = db.get(Document, doc_id)
        if document is None:
            return
        try:
            data = storage.download(document.s3_key)
            text, _ = pdf_text.extract_text(data, document.content_type)
            count = OrgVectorStore(document.org_id).add_document(doc_id, text)
            document.status = DocumentStatus.indexed
            log.info("policy_indexed", doc_id=doc_id, chunks=count)
        except Exception as exc:
            log.exception("policy_index_failed", doc_id=doc_id)
            document.status = DocumentStatus.failed
            document.error = str(exc)[:2000]
        db.commit()
