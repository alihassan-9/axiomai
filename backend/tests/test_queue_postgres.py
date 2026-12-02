"""The audit queue across processes on a real PostgreSQL (the production setup with
several Celery workers). SQLite tests cover one process only; this covers the
pg_advisory_lock path. Skipped unless AXIOM_TEST_POSTGRES_URL points at a
disposable database (CI starts one), for example
postgresql+psycopg2://postgres:postgres@localhost:5432/axiom_test

Each worker is a separate OS process with its own engine and connection pool, as
Celery workers are. The database is wiped at the start of each test.
"""
import multiprocessing as mp
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Audit, AuditStatus, Document, DocumentType, Organisation, User, UserRole

URL = os.environ.get("AXIOM_TEST_POSTGRES_URL", "")
pytestmark = pytest.mark.skipif(not URL.startswith("postgresql"), reason="AXIOM_TEST_POSTGRES_URL not set")
HOLD = 1.5  # seconds each worker holds the slot


def _worker(url: str, audit_id: str, out) -> None:
    """A separate process: wait for the organisation's turn, hold it, record when."""
    from app.services.audit_queue import org_turn
    engine = create_engine(url)
    with Session(engine) as db:
        audit = db.get(Audit, audit_id)
        with org_turn(db, audit):
            start = time.time()
            audit.status = AuditStatus.running
            db.commit()
            time.sleep(HOLD)
            audit.status = AuditStatus.completed
            db.commit()
            out.put((audit_id, start, time.time()))
    engine.dispose()


@pytest.fixture
def pg():
    engine = create_engine(URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


def _audits(engine, org_id: str, n: int) -> list[str]:
    """n pending audits for one organisation, requested one millisecond apart."""
    base = datetime.now(UTC)
    with Session(engine) as db:
        if db.get(Organisation, org_id) is None:
            db.add(Organisation(id=org_id, name=org_id))
            db.add(User(id=f"u-{org_id}", org_id=org_id, email=f"{org_id}@example.com", role=UserRole.analyst,
                        password_hash="x"))
            db.flush()
        ids = []
        for i in range(n):
            doc = Document(org_id=org_id, uploaded_by=f"u-{org_id}", type=DocumentType.invoice,
                           filename=f"{i}.pdf", content_type="application/pdf", s3_key=f"{org_id}/{i}")
            db.add(doc)
            db.flush()
            audit = Audit(org_id=org_id, doc_id=doc.id, triggered_by=f"u-{org_id}", status=AuditStatus.pending,
                          created_at=base + timedelta(milliseconds=i))
            db.add(audit)
            db.flush()
            ids.append(audit.id)
        db.commit()
    return ids


def _run(audit_ids: list[str]) -> dict[str, tuple[float, float]]:
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(URL, a, out)) for a in audit_ids]
    for p in procs:
        p.start()
        time.sleep(0.2)  # started in the given order, so a later request may start first
    results = {}
    for _ in procs:
        audit_id, start, end = out.get(timeout=120)
        results[audit_id] = (start, end)
    for p in procs:
        p.join(timeout=30)
        assert p.exitcode == 0
    return results


def test_one_organisation_runs_one_at_a_time_in_request_order_across_processes(pg):
    first, second, third = _audits(pg, "org-a", 3)
    # Start the latest request first: it must still wait for the two before it.
    spans = _run([third, first, second])
    ordered = [spans[first], spans[second], spans[third]]
    for (_, end), (next_start, _) in zip(ordered, ordered[1:]):
        assert next_start >= end - 0.05, "audits of one organisation overlapped or ran out of order"


def test_different_organisations_run_in_parallel(pg):
    (a,) = _audits(pg, "org-a", 1)
    (b,) = _audits(pg, "org-b", 1)
    spans = _run([a, b])
    (a_start, a_end), (b_start, b_end) = spans[a], spans[b]
    assert a_start < b_end and b_start < a_end, "different organisations were serialised"
