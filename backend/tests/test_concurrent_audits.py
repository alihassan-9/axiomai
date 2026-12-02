"""Several invoices uploaded at once: audits run one at a time per organisation, in
request order, so each one sees every invoice requested before it."""
import os
import threading
import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import orchestrator
from app.models import Audit, AuditStatus
from app.services import audit_queue, audit_runner
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401

KRIV = os.path.join(os.path.dirname(__file__), "fixtures", "real", "kriv_invoice_1337280-1.pdf")


@pytest.fixture
def worker(env, monkeypatch):  # noqa: F811
    """Upload through the API, then run the real worker path in threads."""
    monkeypatch.setattr(audit_runner, "SyncSession", sessionmaker(bind=env))
    queued: list[str] = []

    async def capture(audit_id: str) -> None:
        queued.append(audit_id)

    monkeypatch.setattr("app.api.v1.audit.dispatch", capture)
    client = _client()

    def upload(data: bytes, name: str) -> str:
        resp = client.post("/api/v1/documents/upload", headers=headers("analyst", "analyst"),
                           files={"file": (name, data, "application/pdf")})
        assert resp.status_code == 201, resp.text
        run = client.post("/api/v1/audit/run", headers=headers("analyst", "analyst"), json={"doc_id": resp.json()["id"]})
        assert run.status_code == 202, run.text
        return run.json()["id"]

    return upload, client


def _pdf() -> bytes:
    with open(KRIV, "rb") as fh:
        return fh.read()


def _run_concurrently(audit_ids: list[str], stagger: float = 0.0) -> None:
    threads = []
    for audit_id in audit_ids:
        t = threading.Thread(target=audit_runner.execute_audit, args=(audit_id,))
        t.start()
        threads.append(t)
        time.sleep(stagger)
    for t in threads:
        t.join(timeout=300)
        assert not t.is_alive()


def _codes(engine, audit_id: str) -> set[str]:
    with Session(engine) as db:
        audit = db.get(Audit, audit_id)
        assert audit.status == AuditStatus.completed, audit.error
        f = audit.findings_json
        return {x["code"] for x in f.get("math_findings", []) + f.get("control_findings", [])}


def test_same_file_uploaded_twice_at_once_flags_only_the_second(worker, env):  # noqa: F811
    upload, _ = worker
    first, second = upload(_pdf(), "invoice.pdf"), upload(_pdf(), "invoice-again.pdf")
    _run_concurrently([second, first])  # the later request even starts first
    assert "DUP_FILE" not in _codes(env, first)
    assert "DUP_FILE" in _codes(env, second)


def test_same_invoice_in_a_different_file_at_once_is_caught(worker, env):  # noqa: F811
    """Two different files of one invoice (say one emailed, one scanned), checked together."""
    upload, _ = worker
    first = upload(_pdf(), "invoice.pdf")
    second = upload(_pdf() + b"\n% resaved copy\n", "invoice-copy.pdf")  # different bytes, same invoice
    _run_concurrently([first, second])
    assert "DUP_EXACT" not in _codes(env, first)
    assert "DUP_EXACT" in _codes(env, second)


def test_rechecking_the_original_does_not_flag_it_against_the_copy(worker, env):  # noqa: F811
    upload, client = worker
    first, second = upload(_pdf(), "invoice.pdf"), upload(_pdf(), "invoice-again.pdf")
    _run_concurrently([first, second])
    with Session(env) as db:
        original_doc = db.get(Audit, first).doc_id
    recheck = client.post("/api/v1/audit/run", headers=headers("analyst", "analyst"), json={"doc_id": original_doc})
    _run_concurrently([recheck.json()["id"]])
    codes = _codes(env, recheck.json()["id"])
    assert not {"DUP_FILE", "DUP_EXACT"} & codes


def test_audits_of_one_organisation_never_overlap(worker, env, monkeypatch):  # noqa: F811
    upload, _ = worker
    ids = [upload(_pdf() + f"\n% copy {i}\n".encode(), f"inv-{i}.pdf") for i in range(3)]
    active, peak, lock = [0], [0], threading.Lock()
    real_finish = audit_runner._finish

    def tracked(db, audit, document, state):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        try:
            return real_finish(db, audit, document, state)
        finally:
            with lock:
                active[0] -= 1

    monkeypatch.setattr(audit_runner, "_finish", tracked)
    _run_concurrently(list(reversed(ids)))
    assert peak[0] == 1
    with Session(env) as db:
        started = [db.get(Audit, i).started_at for i in ids]
    assert started == sorted(started)  # request order, although they were started in reverse


def test_stale_audit_does_not_block_the_queue(worker, env, monkeypatch):  # noqa: F811
    upload, _ = worker
    stuck = upload(_pdf(), "stuck.pdf")
    with Session(env) as db:
        audit = db.get(Audit, stuck)
        audit.status = AuditStatus.running
        audit.created_at = audit.created_at - audit_queue.STALE_AFTER * 2
        db.commit()
    later = upload(_pdf() + b"\n% later\n", "later.pdf")
    started = time.monotonic()
    _run_concurrently([later])
    assert time.monotonic() - started < 60
    with Session(env) as db:
        assert db.get(Audit, later).status == AuditStatus.completed


def test_interrupted_audits_are_recovered_after_a_restart(worker, env):  # noqa: F811
    upload, _ = worker
    ids = [upload(_pdf(), "a.pdf"), upload(_pdf() + b"\n% b\n", "b.pdf")]
    with Session(env) as db:
        db.get(Audit, ids[0]).status = AuditStatus.running  # was mid-audit when the server stopped
        db.commit()
    assert audit_runner.recover_interrupted() == 2
    with Session(env) as db:
        statuses = {db.get(Audit, i).status for i in ids}
        assert statuses == {AuditStatus.completed}
        assert db.execute(select(Audit).where(Audit.status != AuditStatus.completed)).first() is None


def test_a_batch_is_read_in_parallel_and_duplicates_are_still_caught(worker, env, monkeypatch):  # noqa: F811
    """Reading (OCR and AI extraction) is the slow part and does not depend on other
    invoices, so it runs outside the organisation's turn. Only the comparison with
    earlier invoices is serialised."""
    from app.agents import extraction
    upload, _ = worker
    ids = [upload(_pdf(), "a.pdf"), upload(_pdf(), "b.pdf"), upload(_pdf(), "c.pdf")]
    real_extract, spans, lock = extraction.run, [], threading.Lock()

    def slow_extract(state):
        start = time.monotonic()
        time.sleep(1.0)  # stands in for OCR and the AI model
        result = real_extract(state)
        with lock:
            spans.append((start, time.monotonic()))
        return result

    monkeypatch.setattr(orchestrator, "_STEPS", [("extraction", slow_extract, 20)] + orchestrator._STEPS[1:])
    _run_concurrently(ids)
    assert len(spans) == 3
    # Every read started before any finished: all three were reading at the same time.
    assert max(s for s, _ in spans) < min(e for _, e in spans), "documents were not read in parallel"
    assert "DUP_FILE" not in _codes(env, ids[0])
    assert "DUP_FILE" in _codes(env, ids[1]) and "DUP_FILE" in _codes(env, ids[2])
    with Session(env) as db:  # the AI summary is written after the turn (no model in tests)
        assert db.get(Audit, ids[0]).findings_json["llm_summary_status"] == "unavailable"
