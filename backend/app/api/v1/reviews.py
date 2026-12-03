"""Human review queue (/api/v1/reviews).

An audit enters the queue when the Risk & Review agent finds a reason a person
must decide (critical or material findings, incomplete evidence, a proposed
correction, a high risk score, duplicates, vendor bank changes).

Decisions:
  confirm           the findings stand as reported
  accept_correction apply the Correction agent's proposal (re-verified symbolically)
  override          the reviewer rejects the findings; notes are mandatory and the
                    detected savings are withdrawn

Segregation of duties: the person who ran the audit cannot decide its review,
unless they are an admin (recorded as a self-review).
"""
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import math_audit
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_analyst
from app.models import Audit, Review, Severity, UserRole, Violation
from app.services import audit_trail

router = APIRouter(prefix="/reviews", tags=["reviews"])


class ReviewOut(BaseModel):
    id: str
    audit_id: str
    status: str
    reasons: list[str]
    risk_score: int
    decision: str
    notes: str
    reviewer_id: str | None
    created_at: datetime
    decided_at: datetime | None
    vendor: str = ""
    invoice_number: str = ""
    grand_total: float | None = None
    currency: str = ""


class DecisionIn(BaseModel):
    decision: Literal["confirm", "accept_correction", "override"]
    notes: str = Field(default="", max_length=5000)


def _out(review: Review, audit: Audit | None) -> ReviewOut:
    invoice = ((audit.findings_json if audit else {}) or {}).get("invoice", {})
    return ReviewOut(id=review.id, audit_id=review.audit_id, status=review.status, reasons=review.reasons or [],
                     risk_score=review.risk_score, decision=review.decision, notes=review.notes,
                     reviewer_id=review.reviewer_id, created_at=review.created_at, decided_at=review.decided_at,
                     vendor=invoice.get("vendor", ""), invoice_number=invoice.get("invoice_number", ""),
                     grand_total=invoice.get("grand_total"), currency=invoice.get("currency", ""))


@router.get("", response_model=list[ReviewOut])
async def list_reviews(status_filter: str = "pending", user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db), limit: int = 200):
    query = select(Review, Audit).join(Audit, Audit.id == Review.audit_id).where(Review.org_id == user.org_id)
    if status_filter != "all":
        query = query.where(Review.status == status_filter)
    rows = (await db.execute(query.order_by(Review.risk_score.desc(), Review.created_at.asc())
                             .limit(min(limit, 1000)))).all()
    return [_out(review, audit) for review, audit in rows]


@router.get("/by-audit/{audit_id}", response_model=list[ReviewOut])
async def reviews_for_audit(audit_id: str, user: CurrentUser = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Review, Audit).join(Audit, Audit.id == Review.audit_id).where(
        Review.org_id == user.org_id, Review.audit_id == audit_id).order_by(Review.created_at))).all()
    return [_out(review, audit) for review, audit in rows]


def _apply_correction(audit: Audit) -> dict:
    findings_json = dict(audit.findings_json or {})
    proposal = findings_json.get("proposed_correction")
    if not proposal:
        raise HTTPException(status.HTTP_409_CONFLICT, "This audit has no proposed correction to accept")
    # Re-verify the proposal now rather than trusting the stored result.
    findings, savings = math_audit.audit_invoice(proposal["invoice"], findings_json.get("exempt_categories") or ())
    findings_json["superseded_result"] = {"invoice": findings_json.get("invoice"),
                                          "math_findings": findings_json.get("math_findings", []),
                                          "savings_amount": audit.savings_amount}
    findings_json["invoice"] = proposal["invoice"]
    findings_json["math_findings"] = findings
    findings_json["math_status"] = math_audit.verification_status(findings)
    findings_json["math_passed"] = not any(f.get("severity") in ("high", "critical") for f in findings)
    audit.savings_amount = round(savings + float(findings_json.get("po_overcharge") or 0.0), 2)
    return findings_json


@router.post("/{review_id}/decide", response_model=ReviewOut)
async def decide(review_id: str, body: DecisionIn, request: Request,
                 user: CurrentUser = Depends(require_analyst), db: AsyncSession = Depends(get_db)):
    review = (await db.execute(select(Review).where(Review.id == review_id, Review.org_id == user.org_id))
              ).scalar_one_or_none()
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Review not found")
    if review.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Review is already {review.status}")
    audit = (await db.execute(select(Audit).where(Audit.id == review.audit_id, Audit.org_id == user.org_id))
             ).scalar_one()
    self_review = audit.triggered_by == user.id
    if self_review and user.role != UserRole.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Segregation of duties: the person who ran an audit cannot review it")
    if body.decision == "override" and len(body.notes.strip()) < 10:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Overriding findings requires notes explaining why (at least 10 characters)")

    findings_json = dict(audit.findings_json or {})
    if body.decision == "accept_correction":
        findings_json = _apply_correction(audit)
        await db.execute(delete(Violation).where(Violation.audit_id == audit.id, Violation.category == "math"))
        for f in findings_json["math_findings"]:
            db.add(Violation(org_id=audit.org_id, audit_id=audit.id, category="math",
                             severity=Severity(f.get("severity", "high")),
                             explanation=f.get("formula", ""), detail_json=f))
    elif body.decision == "override":
        findings_json["savings_before_override"] = audit.savings_amount
        audit.savings_amount = 0.0

    now = datetime.now(UTC)
    findings_json["review"] = {"decision": body.decision, "notes": body.notes, "reviewer_id": user.id,
                               "reviewer_email": user.email, "decided_at": now.isoformat(),
                               "self_review": self_review}
    audit.findings_json = findings_json  # reassign: JSON columns are not mutation-tracked
    decision_text = {"confirm": "confirmed the findings", "accept_correction": "accepted the proposed correction",
                     "override": "overrode the findings"}[body.decision]
    audit.narrative = (audit.narrative or "") + (
        f"\nReviewer decision ({now.date().isoformat()}): {user.email} {decision_text}"
        + (" (self-review by an admin)" if self_review else "") + (f". Notes: {body.notes}" if body.notes else "."))

    review.status, review.decision, review.notes = "decided", body.decision, body.notes
    review.reviewer_id, review.decided_at = user.id, now
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action=f"review.{body.decision}",
                             entity="audit", entity_id=audit.id,
                             ip=request.client.host if request.client else "",
                             detail={"review_id": review.id, "notes": body.notes, "self_review": self_review})
    await db.flush()
    return _out(review, audit)
