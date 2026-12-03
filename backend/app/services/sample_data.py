"""One-click sample data: a new workspace sees real findings within seconds.

Loads the ten demonstration invoices in ``backend/demo_data`` (an overcharge, a tax
error, a policy breach, a messy layout, a clean invoice and more) plus two spending
rules, and starts an audit for each. It runs only on an empty workspace, so samples
never mix with real invoices; every file is labelled "Sample" and the whole load is
written to the activity log. Delete the sample invoices like any other when done.
"""
from __future__ import annotations

import asyncio
import os

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, DocumentStatus, DocumentType, Policy
from app.services import audit_trail

DEMO_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "demo_data")
SAMPLE_INVOICES = [
    "overcharge_invoice.pdf", "tax_error_invoice.pdf", "policy_violation_invoice.pdf", "messy_invoice.pdf",
    "subtotal_mismatch_invoice.pdf", "grandtotal_error_invoice.pdf", "meal_over_cap_invoice.pdf",
    "bulk_hardware_invoice.pdf", "consulting_invoice.pdf", "clean_invoice.pdf",
]
SAMPLE_POLICIES = [
    {"name": "Sample: software spend cap", "description": "Software purchases over $500 need CFO approval",
     "rule_json": {"rules": [{"field": "line_items[].line_total", "operator": "gt", "value": 500, "severity": "high",
                              "message": "Software line over the $500 cap without CFO approval",
                              "when": {"category": "Software"}}]}},
    {"name": "Sample: dual approval over $2,500", "description": "Large invoices need two approvers",
     "rule_json": {"rules": [{"field": "grand_total", "operator": "gt", "value": 2500, "severity": "medium",
                              "message": "Invoice over $2,500 needs dual approval", "when": None}]}},
]


class WorkspaceNotEmpty(ValueError):
    pass


def _read(name: str) -> bytes:
    with open(os.path.join(DEMO_DIR, name), "rb") as fh:
        return fh.read()


async def load(db: AsyncSession, *, org_id: str, user_id: str, ip: str = "") -> list[str]:
    """Store the sample invoices and rules and create their audits. Returns the audit IDs;
    the caller commits, then dispatches them."""
    from app.api.v1.audit import create_audit
    from app.api.v1.documents import store_document

    existing = (await db.execute(select(func.count(Document.id)).where(
        Document.org_id == org_id, Document.type == DocumentType.invoice,
        Document.status != DocumentStatus.deleted))).scalar_one()
    if existing:
        raise WorkspaceNotEmpty("Sample data can only be loaded into a workspace with no invoices yet")

    for policy in SAMPLE_POLICIES:
        db.add(Policy(org_id=org_id, is_active=True, **policy))
    audit_ids = []
    for name in SAMPLE_INVOICES:
        data = await asyncio.to_thread(_read, name)
        document = await store_document(db, org_id=org_id, user_id=user_id, filename=f"Sample - {name}",
                                        content_type="application/pdf", data=data, doc_type=DocumentType.invoice,
                                        ip=ip, action="document.upload", detail={"sample": True})
        audit = await create_audit(db, org_id=org_id, doc_id=document.id, user_id=user_id, ip=ip,
                                   detail={"sample": True})
        audit_ids.append(audit.id)
    await audit_trail.record(db, org_id=org_id, user_id=user_id, action="workspace.sample_data", entity="organisation",
                             entity_id=org_id, ip=ip, detail={"invoices": len(audit_ids),
                                                              "policies": len(SAMPLE_POLICIES)})
    return audit_ids
