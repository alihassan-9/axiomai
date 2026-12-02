"""Accuracy measured on the customer's own invoices (/api/v1/accuracy).

The synthetic suite proves the rules; this measures what customers actually see,
from what their people already do in the product:

- A flagged audit whose review is confirmed or whose correction is accepted was a
  correct catch; an overridden review was a false alarm.
- On an audit Axiom passed, a user can report a missed problem. That is the only way
  to see misses, so the button sits on every audit result.

Feedback is stored with the audit (in its encrypted findings) and in the activity log.
"""
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_analyst
from app.models import Audit, AuditStatus, Review
from app.services import audit_trail

router = APIRouter(prefix="/accuracy", tags=["accuracy"])


class FeedbackIn(BaseModel):
    kind: Literal["missed_problem", "false_alarm"]
    notes: str = Field(min_length=10, max_length=2000)


class AccuracyOut(BaseModel):
    days: int
    audits_completed: int
    flagged_and_decided: int
    confirmed: int
    overridden: int
    passed: int
    missed_reported: int
    false_alarms_reported: int
    flag_precision: float | None  # share of decided flags that were real problems
    missed_rate: float | None  # share of passed audits later reported as missing a problem


@router.post("/audits/{audit_id}/feedback", status_code=status.HTTP_201_CREATED)
async def report_feedback(audit_id: str, body: FeedbackIn, request: Request,
                          user: CurrentUser = Depends(require_analyst), db: AsyncSession = Depends(get_db)):
    audit = (await db.execute(select(Audit).where(Audit.id == audit_id, Audit.org_id == user.org_id))).scalar_one_or_none()
    if audit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audit not found")
    if audit.status != AuditStatus.completed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Audit not completed yet")
    findings = dict(audit.findings_json or {})
    entry = {"kind": body.kind, "notes": body.notes, "user_id": user.id, "at": datetime.now(UTC).isoformat()}
    findings["feedback"] = [*findings.get("feedback", []), entry]
    audit.findings_json = findings
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action=f"accuracy.{body.kind}", entity="audit",
                             entity_id=audit_id, ip=request.client.host if request.client else "")
    return entry


@router.get("", response_model=AccuracyOut)
async def accuracy(days: int = 90, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    days = min(max(days, 1), 730)
    since = datetime.now(UTC) - timedelta(days=days)
    audits = (await db.execute(select(Audit).where(Audit.org_id == user.org_id, Audit.status == AuditStatus.completed,
                                                   Audit.created_at >= since))).scalars().all()
    decisions = {r.audit_id: r.decision for r in (await db.execute(select(Review).where(
        Review.org_id == user.org_id, Review.status == "decided", Review.created_at >= since))).scalars()}
    confirmed = sum(1 for d in decisions.values() if d in ("confirm", "accept_correction"))
    overridden = sum(1 for d in decisions.values() if d == "override")
    passed = missed = false_alarms = 0
    for audit in audits:
        findings = audit.findings_json or {}
        kinds = [f.get("kind") for f in findings.get("feedback", [])]
        false_alarms += kinds.count("false_alarm")
        if not findings.get("review_required") and findings.get("verification_status") == "verified":
            passed += 1
            missed += 1 if "missed_problem" in kinds else 0
    decided = confirmed + overridden
    return AccuracyOut(days=days, audits_completed=len(audits), flagged_and_decided=decided, confirmed=confirmed,
                       overridden=overridden, passed=passed, missed_reported=missed,
                       false_alarms_reported=false_alarms,
                       flag_precision=round(confirmed / decided, 4) if decided else None,
                       missed_rate=round(missed / passed, 4) if passed else None)
