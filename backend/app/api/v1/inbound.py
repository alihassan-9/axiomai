"""System-to-system API (/api/v1/inbound), authenticated by workspace API keys.

For automation tools and scripts: Zapier, Make, n8n or a customer's own code can send
invoices and master data from QuickBooks, Xero, Tally or any other system, and read
the results back. Everything goes through the same checks as the app: file type and
size, plan limits, row validation, and the activity log (recorded against the key).

  POST /inbound/invoices              multipart "file" (PDF, PNG, JPEG)      invoices:write
  POST /inbound/records/{kind}        {"items": [...]}                       records:write
       kind: vendors | purchase-orders | receipts   (all or nothing, like CSV import)
  GET  /inbound/audits/{audit_id}     status and findings of one audit       audits:read
"""
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.audit import create_audit, dispatch
from app.api.v1.documents import FileRejected, check_file, store_document
from app.api.v1.finance import POIn, ReceiptIn, VendorIn
from app.core.database import get_db
from app.core.deps import require_api_key
from app.models import Audit, DocumentType
from app.services import audit_trail, records
from app.services.api_keys import ApiPrincipal
from app.services.quota import QuotaExceeded, check_invoice_quota

router = APIRouter(prefix="/inbound", tags=["inbound"])
MAX_ITEMS = 5000
_MODELS = {"vendors": VendorIn, "purchase-orders": POIn, "receipts": ReceiptIn}


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


@router.post("/invoices", status_code=status.HTTP_202_ACCEPTED)
async def send_invoice(request: Request, file: UploadFile, reference: str = "",
                       key: ApiPrincipal = Depends(require_api_key("invoices:write")),
                       db: AsyncSession = Depends(get_db)):
    """Store an invoice file and start its audit. ``reference`` (optional) is your own ID,
    kept in the activity log so you can match results back."""
    data = await file.read()
    try:
        check_file(file.content_type or "", data)
    except FileRejected as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    try:
        await check_invoice_quota(db, key.org_id)
    except QuotaExceeded as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(exc)) from exc
    detail = {"api_key": key.prefix, "reference": reference[:200]}
    document = await store_document(db, org_id=key.org_id, user_id=None, filename=file.filename or "invoice",
                                    content_type=file.content_type or "", data=data, doc_type=DocumentType.invoice,
                                    ip=_ip(request), action="api.invoice", detail=detail)
    audit = await create_audit(db, org_id=key.org_id, doc_id=document.id, user_id=None, ip=_ip(request),
                               detail=detail)
    await db.commit()  # visible to the worker before dispatch
    await dispatch(audit.id)
    return {"document_id": document.id, "audit_id": audit.id, "status": "queued"}


class RecordsIn(BaseModel):
    items: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_ITEMS)


def _problems(index: int, exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"item {index}: {'.'.join(map(str, e['loc'])) or 'item'}: {e['msg']}" for e in exc.errors()]
    return [f"item {index}: {exc}"]


@router.post("/records/{kind}")
async def send_records(kind: Literal["vendors", "purchase-orders", "receipts"], body: RecordsIn, request: Request,
                       dry_run: bool = False, key: ApiPrincipal = Depends(require_api_key("records:write")),
                       db: AsyncSession = Depends(get_db)):
    """Create or update master data. Every item is checked first; if any is wrong nothing
    is saved and every problem is listed by item number. The staff register cannot be
    sent with an API key (admins import it in the app)."""
    model = _MODELS[kind]
    items: list[Any] = []
    problems: list[str] = []
    for i, raw in enumerate(body.items):
        try:
            items.append(model(**raw))
        except (ValidationError, TypeError) as exc:
            problems += _problems(i, exc)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": f"{len(problems)} problem(s); nothing was saved", "problems": problems[:200]})
    if dry_run:
        return {"created": 0, "updated": 0, "skipped": 0, "checked": len(items), "dry_run": True}
    result = await records.upsert(db, key.org_id, kind, items)
    await audit_trail.record(db, org_id=key.org_id, user_id=None, action=f"api.records.{kind}", entity=kind,
                             ip=_ip(request), detail={"api_key": key.prefix, **result})
    return {**result, "checked": len(items), "dry_run": False}


@router.get("/audits/{audit_id}")
async def read_audit(audit_id: str, key: ApiPrincipal = Depends(require_api_key("audits:read")),
                     db: AsyncSession = Depends(get_db)):
    audit = (await db.execute(select(Audit).where(Audit.id == audit_id, Audit.org_id == key.org_id))
             ).scalar_one_or_none()
    if audit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audit not found")
    f = audit.findings_json or {}
    findings = [{"code": x.get("code"), "severity": x.get("severity"), "title": x.get("check"),
                 "detail": x.get("citation")}
                for k in ("math_findings", "control_findings", "investigation_findings") for x in f.get(k) or []]
    findings += [{"code": "POLICY", "severity": x.get("severity"), "title": x.get("policy_name", "Policy"),
                  "detail": x.get("message")} for x in f.get("policy_findings") or []]
    return {"audit_id": audit.id, "document_id": audit.doc_id, "status": audit.status.value,
            "result": f.get("verification_status"), "overcharge": audit.savings_amount,
            "review_required": f.get("review_required", False), "risk_score": (f.get("risk") or {}).get("score"),
            "findings": findings}
