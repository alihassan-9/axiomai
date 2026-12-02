"""One audit at a time per organisation, in the order they were requested.

Why: every audit compares the invoice with the organisation's earlier invoices
(duplicates, cumulative purchase-order quantities and value). Two invoices checked
at the same moment cannot see each other, so two copies of one invoice uploaded
together would both pass. Running an organisation's audits one after another, in
request order, guarantees each audit sees every invoice requested before it.
Different organisations still run in parallel.

How:
- Inside one process (inline execution) a lock per organisation.
- Across processes (several Celery workers) a PostgreSQL advisory lock on a
  dedicated connection. SQLite (tests, local dev) is single-process, so the
  process lock is enough there.
- Before starting, an audit waits while an earlier-requested audit of the same
  organisation is still pending or running, so a later request cannot overtake an
  earlier one. The wait is bounded, and audits stuck for longer than STALE_AFTER
  (for example after a crash) are ignored, so one lost audit cannot block the queue.
"""
import hashlib
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import and_, or_, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, aliased

from app.models import Audit, AuditStatus

log = structlog.get_logger(__name__)

MAX_WAIT_SECONDS = 180.0
POLL_SECONDS = 0.5
STALE_AFTER = timedelta(minutes=15)

_guard = threading.Lock()
_process_locks: dict[str, threading.Lock] = {}


def _process_lock(org_id: str) -> threading.Lock:
    with _guard:
        return _process_locks.setdefault(org_id, threading.Lock())


def _advisory_key(org_id: str) -> int:
    """A stable signed 64-bit key for pg_advisory_lock."""
    return int.from_bytes(hashlib.sha256(f"audit-queue:{org_id}".encode()).digest()[:8], "big", signed=True)


def earlier_audit_waiting(db: Session, audit: Audit) -> bool:
    """True when an audit of the same organisation requested before this one is
    still pending or running (and not stale)."""
    cutoff = datetime.now(UTC) - STALE_AFTER
    # Compare stored values with stored values inside the database. Binding this audit's
    # timestamp from Python breaks on SQLite, which stores "10:00:00" but binds
    # "10:00:00.000000": as text the shorter sorts first, so two audits created in the
    # same second would each see the other as earlier and wait for each other.
    mine = aliased(Audit)
    created = select(mine.created_at).where(mine.id == audit.id).scalar_subquery()
    earlier = or_(Audit.created_at < created, and_(Audit.created_at == created, Audit.id < audit.id))
    row = db.execute(
        select(Audit.id).where(Audit.org_id == audit.org_id, Audit.id != audit.id,
                               Audit.status.in_((AuditStatus.pending, AuditStatus.running)),
                               Audit.created_at >= cutoff, earlier).limit(1)
    ).first()
    return row is not None


@contextmanager
def org_turn(db: Session, audit: Audit) -> Iterator[None]:
    """Hold the organisation's audit slot for the duration of the block."""
    engine: Engine = db.get_bind()  # type: ignore[assignment]
    postgres = engine.dialect.name == "postgresql"
    lock = _process_lock(audit.org_id)
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    waited = False
    while True:
        # Never wait while holding an open transaction: on SQLite its read lock would
        # stop the audit ahead of us from committing, and that audit holds the slot we
        # are waiting for (a deadlock). Rolling back also gives the check a fresh view.
        db.rollback()
        lock.acquire()
        conn = engine.connect() if postgres else None
        if conn is not None:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _advisory_key(audit.org_id)})
        if not earlier_audit_waiting(db, audit) or time.monotonic() >= deadline:
            if waited and time.monotonic() >= deadline:
                log.warning("audit_queue_wait_exceeded", audit_id=audit.id, org_id=audit.org_id)
            break
        db.rollback()
        _release(lock, conn, audit.org_id)
        waited = True
        time.sleep(POLL_SECONDS)
    try:
        yield
    finally:
        _release(lock, conn, audit.org_id)


def _release(lock: threading.Lock, conn, org_id: str) -> None:
    try:
        if conn is not None:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _advisory_key(org_id)})
            conn.close()
    finally:
        lock.release()
