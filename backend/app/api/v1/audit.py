"""API 3: Audit Engine (/api/v1/audit)."""
import asyncio
import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sse_starlette.sse import EventSourceResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_analyst
from app.models import Audit, AuditStatus, Document, DocumentStatus, DocumentType
from app.schemas import AuditDetailOut, AuditListOut, AuditOut, AuditRunRequest, PageMeta
from app.services import audit_trail
from app.services.events import subscribe_progress

router = APIRouter(prefix="/audit", tags=["audit"])

# The event loop keeps only weak references to tasks; hold inline audits here
# until they finish so they cannot be garbage collected mid-run.
_inline_tasks: set[asyncio.Task] = set()


async def dispatch(audit_id: str) -> None:
    """Start an audit that is already committed (the worker reads it from the database)."""
    if settings.inline_audit_execution:
        from app.services.audit_runner import execute_audit
        task = asyncio.create_task(asyncio.to_thread(execute_audit, audit_id))
        _inline_tasks.add(task)
        task.add_done_callback(_inline_tasks.discard)
    else:
        from app.workers.tasks import run_audit_task
        run_audit_task.delay(audit_id)


async def _create_and_dispatch(doc_id: str, user: CurrentUser, db: AsyncSession,
                               request: Request) -> Audit:
    document = (await db.execute(
        select(Document).where(Document.id == doc_id, Document.org_id == user.org_id,
                               Document.type == DocumentType.invoice,
                               Document.status != DocumentStatus.deleted)
    )).scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice document not found")

    audit = await create_audit(db, org_id=user.org_id, doc_id=doc_id, user_id=user.id,
                               ip=request.client.host if request.client else "")
    await db.commit()  # audit row must be visible to the worker before dispatch
    await dispatch(audit.id)
    return audit


async def create_audit(db: AsyncSession, *, org_id: str, doc_id: str, user_id: str | None,
                       ip: str = "", detail: dict | None = None) -> Audit:
    """Add a pending audit and its history entry. The caller commits, then calls dispatch."""
    audit = Audit(org_id=org_id, doc_id=doc_id, triggered_by=user_id)
    db.add(audit)
    await db.flush()
    await audit_trail.record(db, org_id=org_id, user_id=user_id, action="audit.run",
                             entity="audit", entity_id=audit.id, ip=ip, detail=detail)
    return audit


@router.post("/run", response_model=AuditOut, status_code=status.HTTP_202_ACCEPTED)
async def run_audit(body: AuditRunRequest, request: Request,
                    user: CurrentUser = Depends(require_analyst),
                    db: AsyncSession = Depends(get_db)):
    """Trigger the full 5-agent audit pipeline for an invoice document."""
    return await _create_and_dispatch(body.doc_id, user, db, request)


@router.get("", response_model=AuditListOut)
async def list_audits(user: CurrentUser = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db),
                      page: int = 1, page_size: int = 20,
                      status_filter: AuditStatus | None = None):
    page, page_size = max(1, page), min(max(1, page_size), 100)
    query = select(Audit).where(Audit.org_id == user.org_id)
    if status_filter:
        query = query.where(Audit.status == status_filter)
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (await db.execute(query.order_by(Audit.created_at.desc())
                             .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return AuditListOut(items=[AuditOut.model_validate(r) for r in rows],
                        meta=PageMeta(total=total, page=page, page_size=page_size))


async def _get_owned_audit(audit_id: str, user: CurrentUser, db: AsyncSession,
                           with_violations: bool = False) -> Audit:
    query = select(Audit).where(Audit.id == audit_id, Audit.org_id == user.org_id)
    if with_violations:
        query = query.options(selectinload(Audit.violations))
    audit = (await db.execute(query)).scalar_one_or_none()
    if audit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audit not found")
    return audit


@router.get("/{audit_id}", response_model=AuditDetailOut)
async def get_audit(audit_id: str, user: CurrentUser = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)):
    return await _get_owned_audit(audit_id, user, db, with_violations=True)


@router.get("/{audit_id}/stream")
async def stream_audit(audit_id: str, user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    """SSE stream of real-time agent progress events."""
    audit = await _get_owned_audit(audit_id, user, db)

    async def generator():
        if audit.status in (AuditStatus.completed, AuditStatus.failed):
            yield {"event": "progress", "data": json.dumps({
                "step": "done" if audit.status == AuditStatus.completed else "error",
                "status": audit.status.value, "progress": 100})}
            return
        try:
            async for event in subscribe_progress(audit_id):
                yield {"event": "progress", "data": json.dumps(event)}
        except asyncio.CancelledError:
            return

    return EventSourceResponse(generator())


@router.post("/{audit_id}/rerun", response_model=AuditOut, status_code=status.HTTP_202_ACCEPTED)
async def rerun_audit(audit_id: str, request: Request,
                      user: CurrentUser = Depends(require_analyst),
                      db: AsyncSession = Depends(get_db)):
    """Re-audit the same document with the current policy set."""
    previous = await _get_owned_audit(audit_id, user, db)
    return await _create_and_dispatch(previous.doc_id, user, db, request)


@router.get("/{audit_id}/export")
async def export_audit(audit_id: str, format: str = "csv",
                       user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    audit = await _get_owned_audit(audit_id, user, db, with_violations=True)
    if audit.status != AuditStatus.completed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Audit not completed yet")
    if format == "csv":
        return _export_csv(audit)
    if format == "pdf":
        return _export_pdf(audit)
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "format must be csv or pdf")


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: object) -> object:
    """Neutralise spreadsheet formulas. Finding text quotes the uploaded document,
    so a cell like '=HYPERLINK(...)' must be shown as text, never evaluated."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


_CSV_COLUMNS = ["code", "category", "kind", "severity", "material", "check", "citation", "expected", "actual",
                "delta", "amount_at_risk", "amount_at_risk_base", "policy", "source"]


def _finding_rows(audit: Audit) -> list[dict]:
    """Every finding of the audit, in report order, from the persisted result."""
    data = audit.findings_json or {}
    rows = []
    for f in data.get("math_findings", []) + data.get("control_findings", []):
        rows.append({**f, "source": "symbolic math" if f.get("category") == "math" else "controls"})
    for f in data.get("policy_findings", []):
        rows.append({**f, "category": "policy", "check": f.get("message", ""),
                     "citation": f.get("location", "") + (f" | quote: {f['policy_quote']}" if f.get("policy_quote") else ""),
                     "policy": f.get("policy_name", ""), "source": f.get("source", "")})
    return rows


def _export_csv(audit: Audit) -> StreamingResponse:
    data = audit.findings_json or {}
    invoice = data.get("invoice", {})
    risk = data.get("risk", {})
    review = data.get("review", {})
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for key, value in (("audit_id", audit.id), ("vendor", invoice.get("vendor", "")),
                       ("invoice_number", invoice.get("invoice_number", "")),
                       ("invoice_date", (data.get("normalized") or {}).get("invoice_date") or invoice.get("invoice_date", "")),
                       ("currency", invoice.get("currency", "")), ("grand_total", invoice.get("grand_total")),
                       ("overall_result", data.get("verification_status", "")),
                       ("risk_score", risk.get("score", "")), ("materiality", risk.get("materiality", "")),
                       ("detected_overcharge", audit.savings_amount),
                       ("review_required", data.get("review_required", False)),
                       ("review_decision", review.get("decision", "pending" if data.get("review_required") else "")),
                       ("reviewer", review.get("reviewer_email", "")),
                       ("orchestration", (data.get("orchestration") or {}).get("engine", ""))):
        writer.writerow([key, csv_safe(value)])
    writer.writerow([])
    writer.writerow(_CSV_COLUMNS)
    for f in _finding_rows(audit):
        writer.writerow([csv_safe(f.get(c, "")) for c in _CSV_COLUMNS])
    writer.writerow([])
    writer.writerow(["scope_area", "status", "detail"])
    for s in data.get("scope", []):
        writer.writerow([csv_safe(s.get("area", "")), s.get("status", ""), csv_safe(s.get("detail", ""))])
    buffer.seek(0)
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=audit-{audit.id}.csv"})


# Helvetica in reportlab covers Windows-1252 only; map the report's other symbols.
_PDF_SYMBOLS = {"Σ": "sum", "Δ": "diff", "×": "x", "≥": ">=", "≤": "<="}


def _pdf_text(text: str) -> str:
    for symbol, replacement in _PDF_SYMBOLS.items():
        text = text.replace(symbol, replacement)
    return text.encode("cp1252", "replace").decode("cp1252")


def _export_pdf(audit: Audit) -> StreamingResponse:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _, height = A4
    y = height - 2 * cm

    def write(text: str, font: str = "Helvetica", size: int = 9, width: int = 105) -> None:
        nonlocal y
        pdf.setFont(font, size)
        for raw in _pdf_text(text).split("\n"):
            line = raw or " "
            while line:
                if y < 2 * cm:
                    pdf.showPage()
                    pdf.setFont(font, size)
                    y = height - 2 * cm
                pdf.drawString(2 * cm, y, line[:width])
                line = line[width:]
                y -= 0.45 * cm

    write(f"Audit Report: {audit.id}", "Helvetica-Bold", 15, 70)
    y -= 0.3 * cm
    write(audit.narrative or "No report text")
    rows = _finding_rows(audit)
    if rows:
        y -= 0.4 * cm
        write("Findings register", "Helvetica-Bold", 11)
        for f in rows:
            material = " MATERIAL" if f.get("material") else ""
            write(f"[{str(f.get('severity', '')).upper()}{material}] {f.get('code', f.get('category', ''))} "
                  f"({f.get('source', '')}): {f.get('citation', '')}")
    pdf.save()
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/pdf",
                             headers={"Content-Disposition": f"attachment; filename=audit-{audit.id}.pdf"})
