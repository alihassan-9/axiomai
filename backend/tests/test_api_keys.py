"""Workspace API keys and the system-to-system (/inbound) API."""
import os

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiKey, AuditLog, PurchaseOrder, Vendor
from tests.test_integration import _client, _close_clients, env, headers, run_audit  # noqa: F401

DEMO = os.path.join(os.path.dirname(__file__), "..", "demo_data", "overcharge_invoice.pdf")


@pytest.fixture
def keys(env, monkeypatch):  # noqa: F811
    dispatched: list[str] = []

    async def fake_dispatch(audit_id: str) -> None:
        dispatched.append(audit_id)

    monkeypatch.setattr("app.api.v1.inbound.dispatch", fake_dispatch)
    client = _client()

    def make(*scopes: str) -> str:
        resp = client.post("/api/v1/admin/api-keys", headers=headers("admin", "admin"),
                           json={"name": "Zapier", "scopes": list(scopes)})
        assert resp.status_code == 201, resp.text
        return resp.json()["key"]

    return client, make, dispatched


def test_key_is_shown_once_and_stored_only_as_a_hash(keys, env):  # noqa: F811
    client, make, _ = keys
    raw = make("invoices:write")
    assert raw.startswith("axk_")
    listed = client.get("/api/v1/admin/api-keys", headers=headers("admin", "admin")).json()
    assert "key" not in listed[0] and listed[0]["prefix"] == raw[:12]
    with Session(env) as db:
        stored = db.execute(select(ApiKey)).scalar_one()
        assert raw not in (stored.key_hash, stored.prefix) and len(stored.key_hash) == 64
        assert "api_key.create" in db.execute(select(AuditLog.action)).scalars().all()


def test_invoice_by_api_is_stored_audited_and_logged(keys, env):  # noqa: F811
    client, make, dispatched = keys
    raw = make("invoices:write", "audits:read")
    with open(DEMO, "rb") as fh:
        resp = client.post("/api/v1/inbound/invoices?reference=QB-BILL-77", headers={"X-Api-Key": raw},
                           files={"file": ("bill.pdf", fh.read(), "application/pdf")})
    assert resp.status_code == 202 and resp.json()["status"] == "queued"
    assert dispatched == [resp.json()["audit_id"]]
    read = client.get(f"/api/v1/inbound/audits/{resp.json()['audit_id']}", headers={"Authorization": f"Bearer {raw}"})
    assert read.status_code == 200 and read.json()["status"] == "pending"
    with Session(env) as db:
        detail = db.execute(select(AuditLog.detail).where(AuditLog.action == "api.invoice")).scalar_one()
    assert detail["reference"] == "QB-BILL-77" and detail["api_key"] == raw[:12]


def test_records_are_validated_all_or_nothing(keys, env):  # noqa: F811
    client, make, _ = keys
    raw = make("records:write")
    auth = {"X-Api-Key": raw}
    bad = client.post("/api/v1/inbound/records/purchase-orders", headers=auth,
                      json={"items": [{"po_number": "PO-1", "lines": [{"description": "Bolts", "quantity": 0,
                                                                         "unit_price": 1}]}]})
    assert bad.status_code == 422 and "item 0" in bad.json()["detail"]["problems"][0]
    ok = client.post("/api/v1/inbound/records/vendors", headers=auth,
                     json={"items": [{"name": "Apex Industrial Parts", "bank_account": "PK11ABCD0000009999888877"}]})
    assert ok.json()["created"] == 1
    changed = client.post("/api/v1/inbound/records/vendors", headers=auth,
                          json={"items": [{"name": "Apex Industrial Parts", "bank_account": "PK36SCBL0000001123456702"}]})
    assert changed.json()["vendor_bank_changes"][0]["after"] == "****6702"  # logged like a manual change
    po = client.post("/api/v1/inbound/records/purchase-orders", headers=auth,
                     json={"items": [{"po_number": "PO-7781", "vendor_name": "Apex Industrial Parts", "currency": "usd",
                                      "lines": [{"description": "Steel brackets", "quantity": 8, "unit_price": 30}]}]})
    assert po.json()["created"] == 1
    with Session(env) as db:
        assert db.execute(select(Vendor.bank_account)).scalar_one() == "PK36SCBL0000001123456702"
        assert db.execute(select(PurchaseOrder.currency)).scalar_one() == "USD"
    # the staff register is never reachable with a key
    assert client.post("/api/v1/inbound/records/employees", headers=auth, json={"items": [{"name": "x"}]}).status_code == 422


def test_scopes_revocation_and_isolation(keys, env):  # noqa: F811
    client, make, _ = keys
    raw = make("records:write")
    with open(DEMO, "rb") as fh:
        pdf = fh.read()
    send = lambda key: client.post("/api/v1/inbound/invoices", headers={"X-Api-Key": key},  # noqa: E731
                                   files={"file": ("a.pdf", pdf, "application/pdf")})
    assert send(raw).status_code == 403                         # no invoices:write scope
    assert send(raw[:-1] + ("A" if raw[-1] != "A" else "B")).status_code == 401  # tampered key
    assert send("axk_nothere_" + "x" * 43).status_code == 401
    # a key can never act as a person
    assert client.get("/api/v1/reports/summary", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    # another workspace's audit is invisible
    reader = make("audits:read")
    other = run_audit(env, "doc-x")
    with Session(env) as db:
        from app.models import Audit, Organisation
        db.add(Organisation(id="org2", name="Other"))
        db.flush()
        db.get(Audit, other).org_id = "org2"
        db.commit()
    assert client.get(f"/api/v1/inbound/audits/{other}", headers={"X-Api-Key": reader}).status_code == 404
    key_id = client.get("/api/v1/admin/api-keys", headers=headers("admin", "admin")).json()[-1]["id"]
    assert client.delete(f"/api/v1/admin/api-keys/{key_id}", headers=headers("admin", "admin")).status_code == 204
    assert client.post("/api/v1/inbound/records/vendors", headers={"X-Api-Key": raw},
                       json={"items": [{"name": "V"}]}).status_code == 401   # revoked
    assert client.post("/api/v1/admin/api-keys", headers=headers("analyst", "analyst"),
                       json={"name": "x", "scopes": ["audits:read"]}).status_code == 403  # admins only
