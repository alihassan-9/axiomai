"""API 2: Document Ingestion (/api/v1/documents)."""
import asyncio
import re
import uuid

import structlog

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_user, require_analyst
from app.models import Document, DocumentFingerprint, DocumentStatus, DocumentType, Extraction
from app.schemas import DocumentOut, ExtractionOut, RecoveryIn
from app.services import audit_trail
from app.services.quota import QuotaExceeded, check_invoice_quota
from app.services.audit_context import sha256
from app.services.storage import storage, verify_file_token

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])


_SIGNATURES = {"application/pdf": (b"%PDF-",), "image/png": (b"\x89PNG\r\n\x1a\n",),
               "image/jpeg": (b"\xff\xd8\xff",)}


class FileRejected(ValueError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def check_file(content_type: str, data: bytes) -> None:
    """Raise FileRejected unless the file is an allowed type, within the size limit, and
    its bytes really are the declared type. Shared by uploads and email intake."""
    if content_type not in settings.allowed_upload_type_list:
        raise FileRejected(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                           f"Unsupported type {content_type}; allowed: {settings.allowed_upload_types}")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise FileRejected(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                           f"File exceeds {settings.max_upload_mb} MB limit")
    # The declared type comes from the sender; check the bytes really are that type.
    expected = _SIGNATURES.get(content_type or "")
    if expected and not data.startswith(expected):
        raise FileRejected(status.HTTP_422_UNPROCESSABLE_CONTENT,
                           f"File content does not match its declared type {content_type}")


async def _validate_upload(file: UploadFile) -> bytes:
    data = await file.read()
    try:
        check_file(file.content_type or "", data)
    except FileRejected as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return data


def _safe_key_name(filename: str) -> str:
    """Storage keys use a cleaned name; the original is kept only as the display filename."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", (filename or "").replace("\\", "/").rsplit("/", 1)[-1])
    return name.strip("._")[:120] or "upload"


async def store_document(db: AsyncSession, *, org_id: str, user_id: str | None, filename: str,
                         content_type: str, data: bytes, doc_type: DocumentType, ip: str = "",
                         action: str = "document.upload", detail: dict | None = None) -> Document:
    key = f"{org_id}/{doc_type.value}/{uuid.uuid4().hex}/{_safe_key_name(filename)}"
    # Storage calls are blocking network/disk I/O: run them in a thread so a slow upload
    # does not stall every other request on this worker.
    await asyncio.to_thread(storage.upload, key, data, content_type or "application/octet-stream")
    document = Document(org_id=org_id, uploaded_by=user_id, type=doc_type,
                        filename=(filename or "upload")[:512], content_type=content_type or "",
                        size_bytes=len(data), s3_key=key)
    db.add(document)
    await db.flush()
    db.add(DocumentFingerprint(doc_id=document.id, org_id=org_id, sha256=sha256(data)))
    await audit_trail.record(db, org_id=org_id, user_id=user_id, action=action,
                             entity="document", entity_id=document.id, ip=ip,
                             detail={"filename": document.filename, "type": doc_type.value, **(detail or {})})
    return document


async def _store(db: AsyncSession, user: CurrentUser, file: UploadFile, data: bytes,
                 doc_type: DocumentType, request: Request) -> Document:
    return await store_document(db, org_id=user.org_id, user_id=user.id, filename=file.filename or "upload",
                                content_type=file.content_type or "", data=data, doc_type=doc_type,
                                ip=request.client.host if request.client else "")


@router.post("/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_invoice(request: Request, file: UploadFile,
                         user: CurrentUser = Depends(require_analyst),
                         db: AsyncSession = Depends(get_db)):
    data = await _validate_upload(file)
    try:
        await check_invoice_quota(db, user.org_id)
    except QuotaExceeded as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(exc)) from exc
    return await _store(db, user, file, data, DocumentType.invoice, request)


@router.post("/policy/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_policy(request: Request, file: UploadFile,
                        user: CurrentUser = Depends(require_analyst),
                        db: AsyncSession = Depends(get_db)):
    """Upload a policy PDF; it is chunked + embedded into the org's RAG index."""
    data = await _validate_upload(file)
    document = await _store(db, user, file, data, DocumentType.policy, request)
    document.status = DocumentStatus.processing
    await db.flush()
    _dispatch_indexing(document.id)
    return document


def _dispatch_indexing(doc_id: str) -> None:
    if settings.inline_audit_execution:
        from app.services.audit_runner import index_policy_document
        index_policy_document(doc_id)
    else:
        from app.workers.tasks import index_policy_task
        index_policy_task.delay(doc_id)


@router.get("", response_model=list[DocumentOut])
async def list_documents(user: CurrentUser = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db),
                         type: DocumentType | None = None):
    query = select(Document).where(Document.org_id == user.org_id,
                                   Document.status != DocumentStatus.deleted)
    if type:
        query = query.where(Document.type == type)
    rows = (await db.execute(query.order_by(Document.created_at.desc()))).scalars().all()
    return rows


async def _get_owned_document(doc_id: str, user: CurrentUser, db: AsyncSession) -> Document:
    document = (await db.execute(
        select(Document).where(Document.id == doc_id, Document.org_id == user.org_id)
    )).scalar_one_or_none()
    if document is None or document.status == DocumentStatus.deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(doc_id: str, user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    return await _get_owned_document(doc_id, user, db)


@router.get("/{doc_id}/preview")
async def preview_document(doc_id: str, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    """Short-lived signed URL for in-browser PDF rendering."""
    document = await _get_owned_document(doc_id, user, db)
    return {"url": storage.presigned_url(document.s3_key, minutes=15)}


@router.get("/file/{token}")
async def serve_file(token: str):
    """Serve a stored file, decrypted, via its signed token (both storage backends).

    Auth is the token itself (so it works in an <iframe> without headers); the key
    and expiry are signed with the app secret."""
    key = verify_file_token(token)
    if not key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid or expired link")
    try:
        data = await asyncio.to_thread(storage.download, key)
    except crypto.DecryptionError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Stored file cannot be decrypted")
    except Exception:  # noqa: BLE001 - OSError locally, S3Error on MinIO: both mean not found
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return Response(content=data, media_type=storage.content_type(key),
                    headers={"Cache-Control": "private, no-store"})


@router.get("/{doc_id}/extracted", response_model=ExtractionOut)
async def get_extraction(doc_id: str, user: CurrentUser = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    await _get_owned_document(doc_id, user, db)
    extraction = (await db.execute(
        select(Extraction).where(Extraction.doc_id == doc_id, Extraction.org_id == user.org_id)
        .order_by(Extraction.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    if extraction is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No extraction yet. Run an audit first")
    return extraction


@router.put("/{doc_id}/recovery", response_model=DocumentOut)
async def update_recovery(doc_id: str, body: RecoveryIn, request: Request,
                          user: CurrentUser = Depends(require_analyst),
                          db: AsyncSession = Depends(get_db)):
    """Record what happened to the money Axiom found on this invoice. Kept on the
    document, so it survives re-checks, and written to the activity log."""
    from datetime import UTC, datetime

    document = await _get_owned_document(doc_id, user, db)
    if document.type != DocumentType.invoice or document.status == DocumentStatus.deleted:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Recovery applies to invoices only")
    if body.status == "recovered" and body.amount <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the amount recovered")
    before = {"status": document.recovery_status, "amount": document.recovered_amount}
    document.recovery_status = body.status
    document.recovered_amount = round(body.amount, 2) if body.status == "recovered" else 0.0
    document.recovery_note = body.note.strip()
    document.recovery_updated_at = datetime.now(UTC)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="recovery.update", entity="document",
                             entity_id=doc_id, ip=request.client.host if request.client else "",
                             detail={"before": before, "after": {"status": body.status,
                                                                 "amount": document.recovered_amount}})
    await db.commit()
    await db.refresh(document)
    return document


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: str, request: Request,
                          user: CurrentUser = Depends(require_analyst),
                          db: AsyncSession = Depends(get_db)):
    """Delete a document: the stored file is erased (the database keeps only the
    record that it existed and was deleted, for the audit trail); policy documents
    are also removed from the search index."""
    document = await _get_owned_document(doc_id, user, db)
    document.status = DocumentStatus.deleted
    try:
        await asyncio.to_thread(storage.delete, document.s3_key)
    except Exception as exc:  # noqa: BLE001 - an already-missing file is not an error here
        log.warning("document_file_delete_failed", doc_id=doc_id, error=str(exc))
    if document.type == DocumentType.policy:
        from app.ai.vector_store import OrgVectorStore
        OrgVectorStore(user.org_id).remove_document(doc_id)
    await audit_trail.record(db, org_id=user.org_id, user_id=user.id, action="document.delete",
                             entity="document", entity_id=doc_id,
                             ip=request.client.host if request.client else "")
