"""API 5: Analytics & Reporting (/api/v1/reports)."""
import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.plans import effective_plan
from app.core.deps import CurrentUser, get_current_user
from app.models import Audit, AuditStatus, Document, DocumentStatus, Organisation, Violation
from app.schemas import SummaryReport, TrendPoint
from app.services import value_report
from app.services.report_queries import latest_completed_audit_ids

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary", response_model=SummaryReport)
async def summary(user: CurrentUser = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    org = user.org_id
    total = (await db.execute(select(func.count(Audit.id)).where(Audit.org_id == org))).scalar_one()
    completed = (await db.execute(select(func.count(Audit.id)).where(
        Audit.org_id == org, Audit.status == AuditStatus.completed))).scalar_one()
    failed = (await db.execute(select(func.count(Audit.id)).where(
        Audit.org_id == org, Audit.status == AuditStatus.failed))).scalar_one()
    violations = (await db.execute(select(func.count(Violation.id)).where(
        Violation.org_id == org))).scalar_one()
    savings = (await db.execute(select(func.coalesce(func.sum(Audit.savings_amount), 0.0)).where(
        Audit.id.in_(latest_completed_audit_ids(org))))).scalar_one()
    documents = (await db.execute(select(func.count(Document.id)).where(
        Document.org_id == org, Document.status != DocumentStatus.deleted))).scalar_one()
    clean = (await db.execute(
        select(func.count(Audit.id)).where(
            Audit.org_id == org, Audit.status == AuditStatus.completed,
            ~Audit.id.in_(select(Violation.audit_id).where(Violation.org_id == org)))
    )).scalar_one()
    score = round(100.0 * clean / completed, 1) if completed else 100.0
    # Recovery funnel over each invoice's latest audit with money found.
    funnel = {status: (float(amount or 0.0), int(count), float(recovered or 0.0)) for status, amount, count, recovered in (
        await db.execute(
            select(Document.recovery_status, func.sum(Audit.savings_amount), func.count(Audit.id),
                   func.sum(Document.recovered_amount))
            .join(Document, Document.id == Audit.doc_id)
            .where(Audit.id.in_(latest_completed_audit_ids(org)), Audit.savings_amount > 0,
                   Document.status != DocumentStatus.deleted)
            .group_by(Document.recovery_status))).all()}
    workspace = (await db.execute(select(Organisation).where(Organisation.id == org))).scalar_one_or_none()
    plan = effective_plan(workspace.plan_tier, workspace.trial_ends_at) if workspace else ""
    return SummaryReport(total_audits=total, completed_audits=completed, failed_audits=failed,
                         total_violations=violations, compliance_score=score,
                         total_savings=round(float(savings), 2), documents_processed=documents,
                         claimed_amount=round(funnel.get("claimed", (0, 0, 0))[0], 2),
                         claimed_invoices=funnel.get("claimed", (0, 0, 0))[1],
                         recovered_amount=round(funnel.get("recovered", (0, 0, 0))[2], 2),
                         recovered_invoices=funnel.get("recovered", (0, 0, 0))[1],
                         written_off_amount=round(funnel.get("written_off", (0, 0, 0))[0], 2),
                         open_amount=round(funnel.get("", (0, 0, 0))[0], 2), plan_tier=plan or "")


@router.get("/trends", response_model=list[TrendPoint])
async def trends(days: int = 30, user: CurrentUser = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)):
    """Daily audit/violation/savings counts for the last N days."""
    since = datetime.now(timezone.utc) - timedelta(days=min(days, 365))
    audit_rows = (await db.execute(
        # Savings counted from each document's latest completed audit only.
        select(func.date(Audit.created_at), func.count(Audit.id),
               func.coalesce(func.sum(case(
                   (Audit.id.in_(latest_completed_audit_ids(user.org_id)), Audit.savings_amount),
                   else_=0.0)), 0.0))
        .where(Audit.org_id == user.org_id, Audit.created_at >= since)
        .group_by(func.date(Audit.created_at)))).all()
    violation_rows = (await db.execute(
        select(func.date(Violation.created_at), func.count(Violation.id))
        .where(Violation.org_id == user.org_id, Violation.created_at >= since)
        .group_by(func.date(Violation.created_at)))).all()
    violations_by_day = {str(d): c for d, c in violation_rows}
    return [TrendPoint(date=str(d), audits=count, savings=round(float(s), 2),
                       violations=violations_by_day.get(str(d), 0))
            for d, count, s in sorted(audit_rows)]


@router.get("/savings")
async def savings(user: CurrentUser = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(Audit.id, Audit.doc_id, Audit.savings_amount, Audit.completed_at)
        .where(Audit.id.in_(latest_completed_audit_ids(user.org_id)), Audit.savings_amount > 0)
        .order_by(Audit.savings_amount.desc()).limit(100))).all()
    total = sum(r.savings_amount for r in rows)
    return {"total_savings": round(total, 2),
            "items": [{"audit_id": r.id, "doc_id": r.doc_id, "savings": round(r.savings_amount, 2),
                       "completed_at": r.completed_at.isoformat() if r.completed_at else None}
                      for r in rows]}


@router.get("/vendor/{vendor_name}")
async def vendor_report(vendor_name: str, user: CurrentUser = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    """Audit history for a vendor (matched against extracted invoice JSON)."""
    audits = (await db.execute(
        select(Audit).where(Audit.id.in_(latest_completed_audit_ids(user.org_id)))
        .order_by(Audit.created_at.desc()).limit(500))).scalars().all()
    matched = [a for a in audits
               if vendor_name.lower() in str(a.findings_json.get("invoice", {}).get("vendor", "")).lower()]
    return {
        "vendor": vendor_name,
        "audits": len(matched),
        "total_savings": round(sum(a.savings_amount for a in matched), 2),
        "with_violations": sum(1 for a in matched
                               if a.findings_json.get("math_findings") or a.findings_json.get("policy_findings")),
        "items": [{"audit_id": a.id, "doc_id": a.doc_id, "savings": a.savings_amount,
                   "created_at": a.created_at.isoformat()} for a in matched[:50]],
    }


@router.post("/export")
async def export_report(days: int = 30, user: CurrentUser = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    """CSV export of all audits in a date range."""
    since = datetime.now(timezone.utc) - timedelta(days=min(days, 365))
    audits = (await db.execute(
        select(Audit).where(Audit.org_id == user.org_id, Audit.created_at >= since)
        .order_by(Audit.created_at.desc()))).scalars().all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["audit_id", "doc_id", "status", "savings", "created_at", "completed_at"])
    for a in audits:
        writer.writerow([a.id, a.doc_id, a.status.value, a.savings_amount,
                         a.created_at.isoformat(), a.completed_at.isoformat() if a.completed_at else ""])
    buffer.seek(0)
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=audits-export.csv"})


@router.get("/value")
async def value(days: int = 30, format: str = "pdf", user: CurrentUser = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)):
    """One-page value report for management: money found and recovered, problems, vendors."""
    report = await value_report.build(db, user.org_id, days)
    if format == "json":
        return report
    pdf = value_report.render_pdf(report)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=axiom-value-report-{report['until']}.pdf"})
