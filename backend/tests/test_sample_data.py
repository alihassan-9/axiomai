"""One-click sample data for a new workspace."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, Document, Policy
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401


def test_sample_data_fills_an_empty_workspace_once(env, monkeypatch):  # noqa: F811
    dispatched: list[str] = []

    async def fake_dispatch(audit_id: str) -> None:
        dispatched.append(audit_id)

    monkeypatch.setattr("app.api.v1.audit.dispatch", fake_dispatch)
    client = _client()
    admin = headers("admin", "admin")
    resp = client.post("/api/v1/admin/sample-data", headers=admin)
    assert resp.status_code == 202 and resp.json()["invoices"] == 10
    assert len(dispatched) == 10
    with Session(env) as db:
        names = db.execute(select(Document.filename).where(Document.org_id == "org1")).scalars().all()
        assert len(names) == 10 and all(n.startswith("Sample - ") for n in names)
        assert len(db.execute(select(Policy).where(Policy.org_id == "org1")).scalars().all()) == 2
        assert "workspace.sample_data" in db.execute(select(AuditLog.action)).scalars().all()
    # Never mixed into a workspace that already has invoices.
    assert client.post("/api/v1/admin/sample-data", headers=admin).status_code == 409
    # Admins only.
    assert client.post("/api/v1/admin/sample-data", headers=headers("analyst", "analyst")).status_code == 403
