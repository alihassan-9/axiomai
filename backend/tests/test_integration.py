"""Integration tests: real database (SQLite), real API routes, real persistence.

Covers the paths unit tests cannot: the audit context built from the database,
persisting a pipeline result, the review queue and its decisions (including
segregation of duties), finance master data endpoints, journals, reconciliation,
exports and auth hardening.
"""
import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.agents import orchestrator
from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import (Audit, AuditStatus, Document, DocumentType, Organisation, PurchaseOrder, Review, User,
                        UserRole, Vendor, Violation)
from app.services import audit_runner
from app.services.audit_context import build_context

INVOICE_TEXT = """Apex Industrial Parts
Invoice Number: INV-2026-2117
Invoice Date: 2026-06-10
PO Number: PO-7781
Steel brackets (box of 50) Hardware 8 $30.00 $285.00
Subtotal: $285.00
Tax (0%): $0.00
Grand Total: $285.00
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    """One SQLite file shared by the async API and the sync worker code."""
    url = tmp_path / "test.db"
    sync_engine = create_engine(f"sqlite:///{url}")
    Base.metadata.create_all(sync_engine)
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{url}", poolclass=NullPool)
    sessions = async_sessionmaker(async_engine, expire_on_commit=False)

    async def _db():
        async with sessions() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _db
    # The async Redis client is created lazily per process; reset it so it binds to this test's loop.
    monkeypatch.setattr("app.core.security._redis", None)
    # A fresh fake Redis per test: rate-limit and lockout counters must not carry over.
    monkeypatch.setattr("app.core.redis_client._fake_server", None)
    for module in ("extraction", "policy_compliance", "correction"):
        monkeypatch.setattr(f"app.agents.{module}.llm.generate_json", lambda *a, **k: None)
    monkeypatch.setattr("app.agents.report.llm.generate", lambda *a, **k: None)
    monkeypatch.setattr(orchestrator, "publish_progress", lambda *a, **k: None)

    with Session(sync_engine) as db:
        db.add(Organisation(id="org1", name="Org"))
        db.flush()
        db.add_all([User(id="analyst", org_id="org1", email="analyst@example.com", role=UserRole.analyst,
                         password_hash=hash_password("analyst-pass-1")),
                    User(id="reviewer", org_id="org1", email="reviewer@example.com", role=UserRole.analyst,
                         password_hash=hash_password("reviewer-pass-1")),
                    User(id="admin", org_id="org1", email="admin@example.com", role=UserRole.admin,
                         password_hash=hash_password("admin-pass-123"))])
        db.commit()
    yield sync_engine
    app.dependency_overrides.clear()
    asyncio.run(async_engine.dispose())


_clients: list[TestClient] = []


def _client() -> TestClient:
    """One event loop for every request of a test (a bare TestClient opens a new loop per call)."""
    client = TestClient(app)
    client.__enter__()
    _clients.append(client)
    return client


@pytest.fixture(autouse=True)
def _close_clients():
    yield
    while _clients:
        _clients.pop().__exit__(None, None, None)


def headers(user_id: str, role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id, 'org1', role)}"}


def run_audit(engine, doc_id: str, text: str = INVOICE_TEXT, data: bytes | None = None) -> str:
    """Drive the real worker path (context from DB, pipeline, persistence) for one document."""
    with Session(engine) as db:
        if db.get(Document, doc_id) is None:
            db.add(Document(id=doc_id, org_id="org1", uploaded_by="analyst", type=DocumentType.invoice,
                            filename=f"{doc_id}.pdf", content_type="text/plain", s3_key=doc_id))
            db.flush()
        audit = Audit(org_id="org1", doc_id=doc_id, triggered_by="analyst", status=AuditStatus.running)
        db.add(audit)
        db.flush()
        document = db.get(Document, doc_id)
        state = {"audit_id": audit.id, "org_id": "org1", "doc_id": doc_id, "raw_text": text, "pdf_bytes": b"",
                 "content_type": "text/plain", "policies": [], "retries": 0,
                 "context": build_context(db, "org1", doc_id, data or text.encode(), [], today=date(2026, 6, 15))}
        final = orchestrator.run_pipeline(state)
        audit_runner.persist_result(db, audit, document, final)
        return audit.id


def test_full_audit_against_master_data_routes_to_review(env):
    client = _client()
    analyst = headers("analyst", "analyst")
    assert client.post("/api/v1/finance/vendors", headers=analyst,
                       json={"name": "Apex Industrial Parts", "country": "US"}).status_code == 201
    po = {"po_number": "PO-7781", "vendor_name": "Apex Industrial Parts", "currency": "USD",
          "order_date": "2026-06-01", "lines": [{"description": "Steel brackets (box of 50)", "quantity": 8,
                                                 "unit_price": 30.0}]}
    assert client.post("/api/v1/finance/purchase-orders", headers=analyst, json=po).status_code == 201

    audit_id = run_audit(env, "doc1")
    with Session(env) as db:
        audit = db.get(Audit, audit_id)
        data = audit.findings_json
        codes = {f["code"] for f in data["math_findings"] + data["control_findings"]}
        assert {"MATH_LINE", "GRN_MISSING"} <= codes          # $45 arithmetic error, no goods receipt
        assert audit.savings_amount == 45.0
        assert data["matched_vendor"] == "Apex Industrial Parts"
        assert data["orchestration"]["engine"] in ("google-adk", "sequential")
        assert {s["area"] for s in data["scope"]} >= {"arithmetic", "three_way_match", "vendor", "duplicates"}
        assert db.execute(select(Violation).where(Violation.audit_id == audit_id,
                                                  Violation.category == "matching")).scalars().first()
        review = db.execute(select(Review).where(Review.audit_id == audit_id)).scalar_one()
        assert review.status == "pending" and review.reasons

    # The queue lists it; the analyst who ran it may not decide it.
    queue = client.get("/api/v1/reviews", headers=analyst).json()
    assert [r["audit_id"] for r in queue] == [audit_id]
    review_id = queue[0]["id"]
    blocked = client.post(f"/api/v1/reviews/{review_id}/decide", headers=analyst, json={"decision": "confirm"})
    assert blocked.status_code == 403

    reviewer = headers("reviewer", "analyst")
    short = client.post(f"/api/v1/reviews/{review_id}/decide", headers=reviewer,
                        json={"decision": "override", "notes": "no"})
    assert short.status_code == 422
    ok = client.post(f"/api/v1/reviews/{review_id}/decide", headers=reviewer,
                     json={"decision": "confirm", "notes": "Checked against the PO"})
    assert ok.status_code == 200 and ok.json()["decision"] == "confirm"
    again = client.post(f"/api/v1/reviews/{review_id}/decide", headers=reviewer, json={"decision": "confirm"})
    assert again.status_code == 409

    exported = client.get(f"/api/v1/audit/{audit_id}/export?format=csv", headers=analyst)
    assert exported.status_code == 200
    body = exported.text
    assert "MATH_LINE" in body and "review_decision,confirm" in body and "reviewer,reviewer@example.com" in body
    pdf = client.get(f"/api/v1/audit/{audit_id}/export?format=pdf", headers=analyst)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_duplicate_detection_across_audits(env):
    first = run_audit(env, "doc-a")
    second = run_audit(env, "doc-b")   # same text and bytes: same file, same invoice number
    with Session(env) as db:
        codes = {f["code"] for f in db.get(Audit, second).findings_json["control_findings"]}
        assert {"DUP_FILE", "DUP_EXACT"} <= codes
        assert not {f["code"] for f in db.get(Audit, first).findings_json["control_findings"]} & {"DUP_FILE", "DUP_EXACT"}


def test_rerun_supersedes_open_review(env):
    first = run_audit(env, "doc-r")
    second = run_audit(env, "doc-r")
    with Session(env) as db:
        statuses = {r.audit_id: r.status for r in db.execute(select(Review)).scalars()}
        assert statuses[first] == "superseded" and statuses[second] == "pending"
        # A rerun of the same document is not its own duplicate.
        assert "DUP_EXACT" not in {f["code"] for f in db.get(Audit, second).findings_json["control_findings"]}


def test_accept_correction_reverifies(env, monkeypatch):
    fixed = {"vendor": "Apex Industrial Parts", "invoice_number": "INV-2026-2117", "currency": "USD",
             "line_items": [{"description": "Steel brackets (box of 50)", "category": "Hardware", "quantity": 8,
                             "unit_price": 30.0, "line_total": 240.0}],
             "subtotal": 240.0, "tax_rate": 0.0, "tax_amount": 0.0, "grand_total": 240.0}
    # All agents share one llm module: answer only the Correction agent's re-check prompt.
    monkeypatch.setattr("app.agents.correction.llm.generate_json",
                        lambda prompt, system="": fixed if "re-checking" in system else None)
    monkeypatch.setattr("app.agents.correction.CONFIDENCE_THRESHOLD", 1.01)  # force the correction path
    # The proposal must be grounded: 240.00 has to appear in the document for it to be kept.
    audit_id = run_audit(env, "doc-c", INVOICE_TEXT + "Note: 8 x $30.00 = $240.00 as quoted\n")
    client = _client()
    review = client.get("/api/v1/reviews", headers=headers("admin", "admin")).json()[0]
    resp = client.post(f"/api/v1/reviews/{review['id']}/decide", headers=headers("reviewer", "analyst"),
                       json={"decision": "accept_correction", "notes": "OCR misread confirmed on the scan"})
    assert resp.status_code == 200
    with Session(env) as db:
        audit = db.get(Audit, audit_id)
        assert audit.savings_amount == 0.0
        assert audit.findings_json["superseded_result"]["savings_amount"] == 45.0
        assert "accepted the proposed correction" in audit.narrative


def test_finance_endpoints_validate_and_scope(env):
    client = _client()
    admin, analyst = headers("admin", "admin"), headers("analyst", "analyst")
    assert client.put("/api/v1/finance/settings", headers=analyst, json={}).status_code == 403
    s = client.put("/api/v1/finance/settings", headers=admin,
                   json={"jurisdiction": "pk", "base_currency": "pkr", "materiality_amount": 5000}).json()
    assert s["jurisdiction"] == "PK" and s["base_currency"] == "PKR"
    bad_date = client.post("/api/v1/finance/purchase-orders", headers=analyst,
                           json={"po_number": "P1", "order_date": "31/02/2026",
                                 "lines": [{"description": "x", "quantity": 1, "unit_price": 1}]})
    assert bad_date.status_code == 422
    for code, name, kind in (("5000", "Office expenses", "expense"), ("2000", "Accounts payable", "liability")):
        assert client.post("/api/v1/finance/accounts", headers=admin,
                           json={"code": code, "name": name, "type": kind}).status_code == 201
    check = client.post("/api/v1/finance/journal-entries/validate", headers=analyst, json={
        "lines": [{"account": "5000", "debit": 100}, {"account": "2000", "credit": 90}]}).json()
    assert not check["valid"] and check["findings"][0]["code"] == "JE_UNBALANCED"
    rec = client.post("/api/v1/finance/reconciliations", headers=analyst, json={
        "bank": [{"date": "2026-06-01", "amount": "-500"}], "ledger": [{"date": "2026-06-02", "amount": -500}]})
    assert rec.status_code == 201 and rec.json()["result"]["reconciled"]


def test_vendor_bank_change_is_logged_with_before_and_after(env):
    client = _client()
    analyst = headers("analyst", "analyst")
    vendor = client.post("/api/v1/finance/vendors", headers=analyst,
                         json={"name": "Apex", "bank_account": "PK1"}).json()
    client.put(f"/api/v1/finance/vendors/{vendor['id']}", headers=analyst, json={"name": "Apex", "bank_account": "PK2"})
    log = client.get("/api/v1/admin/audit-log", headers=headers("admin", "admin")).json()
    update = next(e for e in log if e["action"] == "vendor.update")
    assert update["detail"]["before"]["bank_account"] == "PK1"
    assert update["detail"]["after"]["bank_account"] == "PK2"
    with Session(env) as db:
        assert db.execute(select(Vendor)).scalar_one().bank_account == "PK2"


def test_password_change_requires_current_password(env):
    client = _client()
    analyst = headers("analyst", "analyst")
    assert client.put("/api/v1/auth/me", headers=analyst, json={"password": "new-password-1"}).status_code == 403
    assert client.put("/api/v1/auth/me", headers=analyst,
                      json={"password": "new-password-1", "current_password": "wrong"}).status_code == 403
    assert client.put("/api/v1/auth/me", headers=analyst,
                      json={"password": "new-password-1", "current_password": "analyst-pass-1"}).status_code == 200


def test_tenant_isolation_on_reviews_and_finance(env):
    run_audit(env, "doc-t")
    with Session(env) as db:
        db.add(Organisation(id="org2", name="Other"))
        db.flush()
        db.add(User(id="outsider", org_id="org2", email="o@example.com", role=UserRole.admin, password_hash="x"))
        db.add(PurchaseOrder(org_id="org1", po_number="SECRET-1", lines=[]))
        db.commit()
    client = _client()
    outsider = {"Authorization": f"Bearer {create_access_token('outsider', 'org2', 'admin')}"}
    assert client.get("/api/v1/reviews?status_filter=all", headers=outsider).json() == []
    assert client.get("/api/v1/finance/purchase-orders", headers=outsider).json() == []
    with Session(env) as db:
        review_id = db.execute(select(Review.id)).scalars().first()
    assert client.post(f"/api/v1/reviews/{review_id}/decide", headers=outsider,
                       json={"decision": "confirm"}).status_code == 404


def test_upload_rejects_content_that_does_not_match_type(env):
    client = _client()
    resp = client.post("/api/v1/documents/upload", headers=headers("analyst", "analyst"),
                       files={"file": ("fake.png", b"MZ\x90\x00 not a png", "image/png")})
    assert resp.status_code == 422
