"""A workspace's data: full export (data portability) and permanent deletion (erasure).

Export: one zip with every record of the workspace as JSON (sensitive columns
decrypted, so the customer can read them) and every stored document in its original
form. Password hashes, two-factor secrets, recovery codes and the email-intake token
are never exported.

Delete: removes every stored file, every record and the policy search index. The
tamper-evident activity log (audit_log) is kept: it is append-only by design
(a database trigger refuses deletes), it identifies the workspace only by its id,
and its entries hold masked values. The privacy policy states this.
"""
import asyncio
import io
import json
import os
import shutil
import zipfile
from datetime import UTC, date, datetime
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import (Account, ApiKey, Audit, AuditSettings, Document, DocumentFingerprint, Employee, Extraction,
                        FxRate, GoodsReceipt, InboundEmail, Integration, JournalEntry, Organisation, Policy, PurchaseOrder,
                        Reconciliation, Review, TaxRule, User, Vendor, Violation)
from app.services.storage import storage

log = structlog.get_logger(__name__)

# Children before parents, so foreign keys never block a delete.
TENANT_MODELS = (Violation, Review, Extraction, DocumentFingerprint, InboundEmail, JournalEntry, Reconciliation,
                 Account, Audit, Policy, Document, Vendor, Employee, PurchaseOrder, GoodsReceipt, TaxRule, FxRate,
                 AuditSettings, ApiKey, Integration)
# Secrets never leave in an export: sign-in material, API key hashes, connector credentials.
_NEVER_EXPORTED = {"password_hash", "totp_secret", "recovery_codes", "totp_last_step", "inbound_token",
                   "session_version", "key_hash", "config"}


def _plain(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "value"):  # enums
        return value.value
    return value


def _record(row: Any) -> dict[str, Any]:
    return {c.key: _plain(getattr(row, c.key)) for c in row.__mapper__.column_attrs if c.key not in _NEVER_EXPORTED}


async def export_zip(db: AsyncSession, org_id: str) -> bytes:
    org = await db.get(Organisation, org_id)
    data: dict[str, Any] = {"exported_at": datetime.now(UTC).isoformat(), "organisation": _record(org),
                            "users": [_record(u) for u in (await db.execute(
                                select(User).where(User.org_id == org_id))).scalars()]}
    for model in reversed(TENANT_MODELS):
        rows = (await db.execute(select(model).where(model.org_id == org_id))).scalars().all()
        data[model.__tablename__] = [_record(r) for r in rows]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps(data, indent=2, default=str))
        archive.writestr("README.txt", "data.json holds every record of the workspace, one list per table.\n"
                                       "files/ holds each stored document as uploaded, named <document id>_<filename>.\n")
        for doc in data["documents"]:
            if doc.get("status") == "deleted":
                continue
            try:
                content = await asyncio.to_thread(storage.download, doc["s3_key"])
            except Exception as exc:  # noqa: BLE001 - a missing file is listed, not fatal to the export
                archive.writestr(f"files/{doc['id']}_MISSING.txt", f"stored file unavailable: {exc}")
                continue
            archive.writestr(f"files/{doc['id']}_{os.path.basename(doc['filename'])}", content)
    return buffer.getvalue()


async def delete_workspace(db: AsyncSession, org_id: str) -> dict[str, int]:
    keys = (await db.execute(select(Document.s3_key).where(Document.org_id == org_id))).scalars().all()
    removed = 0
    for key in keys:
        try:
            await asyncio.to_thread(storage.delete, key)
            removed += 1
        except Exception as exc:  # noqa: BLE001 - an already-missing file is not an error here
            log.warning("workspace_delete_file_failed", org_id=org_id, error=str(exc))
    counts: dict[str, int] = {}
    for model in TENANT_MODELS:
        result = await db.execute(delete(model).where(model.org_id == org_id))
        counts[model.__tablename__] = result.rowcount or 0
    counts["users"] = (await db.execute(delete(User).where(User.org_id == org_id))).rowcount or 0
    await db.execute(delete(Organisation).where(Organisation.id == org_id))
    shutil.rmtree(os.path.join(settings.vector_store_dir, org_id), ignore_errors=True)
    counts["files"] = removed
    return counts
