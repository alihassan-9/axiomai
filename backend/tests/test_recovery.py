"""Money recovery: found -> claimed -> recovered, kept per invoice and logged."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import Audit, AuditLog, User, UserRole
from tests.test_integration import _client, _close_clients, env, headers, run_audit  # noqa: F401


def _doc_with_overcharge(engine) -> str:
    audit_id = run_audit(engine, "doc1")  # $45 overcharge
    with Session(engine) as db:
        return db.get(Audit, audit_id).doc_id


def test_recovery_funnel_and_activity_log(env):  # noqa: F811
    doc_id = _doc_with_overcharge(env)
    client = _client()
    analyst = headers("analyst", "analyst")
    summary = client.get("/api/v1/reports/summary", headers=analyst).json()
    assert (summary["total_savings"], summary["open_amount"], summary["recovered_amount"]) == (45.0, 45.0, 0.0)

    claimed = client.put(f"/api/v1/documents/{doc_id}/recovery", headers=analyst,
                         json={"status": "claimed", "note": "credit note requested from Apex"})
    assert claimed.status_code == 200 and claimed.json()["recovery_status"] == "claimed"
    summary = client.get("/api/v1/reports/summary", headers=analyst).json()
    assert (summary["claimed_amount"], summary["claimed_invoices"], summary["open_amount"]) == (45.0, 1, 0.0)

    done = client.put(f"/api/v1/documents/{doc_id}/recovery", headers=analyst,
                      json={"status": "recovered", "amount": 45, "note": "credit note CN-118 received"})
    assert done.json()["recovered_amount"] == 45.0
    summary = client.get("/api/v1/reports/summary", headers=analyst).json()
    assert (summary["recovered_amount"], summary["recovered_invoices"], summary["claimed_amount"]) == (45.0, 1, 0.0)
    assert summary["plan_tier"] == "trial"

    with Session(env) as db:
        actions = db.execute(select(AuditLog.action).where(AuditLog.org_id == "org1")).scalars().all()
    assert actions.count("recovery.update") == 2


def test_recovery_needs_an_amount_and_an_analyst(env):  # noqa: F811
    doc_id = _doc_with_overcharge(env)
    with Session(env) as db:
        db.add(User(id="viewer1", org_id="org1", email="viewer@example.com", role=UserRole.viewer,
                    password_hash=hash_password("viewer-pass-1")))
        db.commit()
    client = _client()
    url = f"/api/v1/documents/{doc_id}/recovery"
    assert client.put(url, headers=headers("analyst", "analyst"),
                      json={"status": "recovered", "amount": 0}).status_code == 422
    assert client.put(url, headers=headers("analyst", "analyst"),
                      json={"status": "paid_back", "amount": 5}).status_code == 422
    assert client.put(url, headers=headers("viewer1", "viewer"), json={"status": "claimed"}).status_code == 403
    assert client.put("/api/v1/documents/nope/recovery", headers=headers("analyst", "analyst"),
                      json={"status": "claimed"}).status_code == 404


def test_value_report_for_management(env):  # noqa: F811
    doc_id = _doc_with_overcharge(env)
    client = _client()
    analyst = headers("analyst", "analyst")
    client.put(f"/api/v1/documents/{doc_id}/recovery", headers=analyst, json={"status": "recovered", "amount": 40})
    report = client.get("/api/v1/reports/value?format=json", headers=analyst).json()
    assert report["invoices"] == 1 and report["currency"] == "USD"
    assert report["money"] == {"found": 45.0, "claimed": 0.0, "recovered": 40.0, "written_off": 0.0, "open": 0.0}
    assert report["top_vendors"] == [{"vendor": "Apex Industrial Parts", "found": 45.0}]
    assert "MATH_LINE" in {p["code"] for p in report["top_problems"]}
    pdf = client.get("/api/v1/reports/value", headers=analyst)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"
