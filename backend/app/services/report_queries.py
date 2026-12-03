"""Shared reporting queries.

An invoice can be audited many times (reruns after a policy change, or a retry).
Totals such as savings must count each document once, using its most recent
completed audit; summing every audit row would multiply the same overcharge.
"""
from sqlalchemy import Select, func, select

from app.models import Audit, AuditStatus


def latest_completed_audit_ids(org_id: str) -> Select:
    """SELECT of audit ids: the newest completed audit for each document of the org."""
    latest = (
        select(Audit.doc_id, func.max(Audit.created_at).label("latest_at"))
        .where(Audit.org_id == org_id, Audit.status == AuditStatus.completed)
        .group_by(Audit.doc_id)
        .subquery()
    )
    return (
        select(Audit.id)
        .join(latest, (Audit.doc_id == latest.c.doc_id) & (Audit.created_at == latest.c.latest_at))
        .where(Audit.org_id == org_id, Audit.status == AuditStatus.completed)
    )
