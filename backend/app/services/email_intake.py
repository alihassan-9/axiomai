"""Email intake: invoices forwarded to a workspace address become audits automatically.

Postmark receives the email and POSTs it as JSON to /api/v1/intake/postmark. Each
workspace's address is "<local>+<token>@<domain>"; Postmark returns the part after "+"
as MailboxHash, which identifies the workspace. The token is random and rotatable
because anyone who knows the address can send invoices in.

Every attachment goes through the same checks as a manual upload (type, size, and the
bytes matching the declared type). Emails are recorded by Message-ID, so a webhook
retry for an email already handled does nothing.
"""
import base64
import binascii
import secrets
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import DocumentType, InboundEmail, Organisation
from app.services import audit_trail

MAX_ATTACHMENTS = 20
_BY_EXTENSION = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def enabled() -> bool:
    return "@" in settings.postmark_inbound_address


def new_token() -> str:
    return secrets.token_hex(12)  # 96 bits: not guessable, short enough for an email address


def address_for(token: str) -> str:
    local, domain = settings.postmark_inbound_address.strip().split("@", 1)
    return f"{local}+{token}@{domain}"


async def ensure_token(db: AsyncSession, org: Organisation) -> str:
    if not org.inbound_token:
        org.inbound_token = new_token()
        await db.flush()
    return org.inbound_token


def mailbox_hash(payload: dict[str, Any]) -> str:
    """The workspace token: MailboxHash, or the "+" part of any recipient as a fallback."""
    token = str(payload.get("MailboxHash") or "").strip()
    if token:
        return token
    for key in ("ToFull", "CcFull", "BccFull"):
        for recipient in payload.get(key) or []:
            token = str((recipient or {}).get("MailboxHash") or "").strip()
            if token:
                return token
    return ""


def content_type_of(attachment: dict[str, Any]) -> str:
    """Declared type, or the type implied by the file name when mail clients send the
    generic application/octet-stream. The bytes are still checked against it later."""
    declared = str(attachment.get("ContentType") or "").split(";", 1)[0].strip().lower()
    if declared in ("", "application/octet-stream", "binary/octet-stream"):
        name = str(attachment.get("Name") or "").lower()
        for ext, guessed in _BY_EXTENSION.items():
            if name.endswith(ext):
                return guessed
    return "image/jpeg" if declared == "image/jpg" else declared


@dataclass
class IntakeResult:
    status: str  # processed | no_invoices | duplicate
    accepted: int = 0
    rejected: list[dict[str, str]] = field(default_factory=list)
    audit_ids: list[str] = field(default_factory=list)


async def process(db: AsyncSession, org: Organisation, payload: dict[str, Any]) -> IntakeResult:
    """Store each valid attachment as an invoice and queue an audit. Commits on success;
    the caller then dispatches result.audit_ids."""
    # Imported here: the API modules import the service layer, not the other way round.
    from app.api.v1.audit import create_audit
    from app.api.v1.documents import FileRejected, check_file, store_document
    from app.services.quota import QuotaExceeded, check_invoice_quota

    message_id = str(payload.get("MessageID") or "").strip()[:255]
    if message_id:
        seen = (await db.execute(select(InboundEmail.id).where(
            InboundEmail.org_id == org.id, InboundEmail.message_id == message_id))).first()
        if seen:
            return IntakeResult(status="duplicate")
    sender = str((payload.get("FromFull") or {}).get("Email") or payload.get("From") or "")[:320]
    subject = str(payload.get("Subject") or "")[:500]
    source = {"source": "email", "sender": sender, "message_id": message_id}

    result = IntakeResult(status="processed")
    attachments = payload.get("Attachments") or []
    for index, attachment in enumerate(attachments):
        name = str(attachment.get("Name") or f"attachment-{index + 1}")
        if index >= MAX_ATTACHMENTS:
            result.rejected.append({"name": name, "reason": f"more than {MAX_ATTACHMENTS} attachments"})
            continue
        content_type = content_type_of(attachment)
        # Logos and signatures embedded in the email body are inline images, not invoices.
        if attachment.get("ContentID") and content_type.startswith("image/"):
            result.rejected.append({"name": name, "reason": "inline image in the email body"})
            continue
        try:
            data = base64.b64decode(str(attachment.get("Content") or ""), validate=True)
            check_file(content_type, data)
        except (binascii.Error, ValueError) as exc:
            reason = str(exc) if isinstance(exc, FileRejected) else "attachment could not be decoded"
            result.rejected.append({"name": name, "reason": reason})
            continue
        try:
            await check_invoice_quota(db, org.id)
        except QuotaExceeded as exc:
            result.rejected.append({"name": name, "reason": str(exc)})
            continue
        document = await store_document(db, org_id=org.id, user_id=None, filename=name,
                                        content_type=content_type, data=data, doc_type=DocumentType.invoice,
                                        action="document.email_intake", detail=source)
        audit = await create_audit(db, org_id=org.id, doc_id=document.id, user_id=None, detail=source)
        result.audit_ids.append(audit.id)
    result.accepted = len(result.audit_ids)
    if not result.accepted:
        result.status = "no_invoices"

    db.add(InboundEmail(org_id=org.id, message_id=message_id or secrets.token_hex(16), sender=sender,
                        subject=subject, status=result.status, accepted=result.accepted,
                        rejected=result.rejected, audit_ids=result.audit_ids))
    await audit_trail.record(db, org_id=org.id, user_id=None, action="email.received", entity="inbound_email",
                             detail={**source, "subject": subject, "accepted": result.accepted,
                                     "rejected": len(result.rejected)})
    try:
        await db.commit()
    except IntegrityError:  # the same email arrived twice at the same moment
        await db.rollback()
        return IntakeResult(status="duplicate")
    return result
