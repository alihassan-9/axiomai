"""Data portability and erasure: workspace export, workspace deletion, and deleting a
document erases its stored file."""
import io
import json
import zipfile

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import AuditLog, Document, Organisation, User, Vendor
from app.services.storage import storage
from tests.test_integration import _client, _close_clients, env, headers, run_audit  # noqa: F401

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def _upload(client) -> str:
    resp = client.post("/api/v1/documents/upload", headers=headers("analyst", "analyst"),
                       files={"file": ("invoice.pdf", PDF, "application/pdf")})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_deleting_a_document_erases_the_stored_file(env):
    client = _client()
    doc_id = _upload(client)
    with Session(env) as db:
        key = db.get(Document, doc_id).s3_key
    assert storage.download(key) == PDF
    assert client.delete(f"/api/v1/documents/{doc_id}", headers=headers("analyst", "analyst")).status_code == 204
    with pytest.raises(Exception):
        storage.download(key)


def test_export_has_every_record_and_file_but_no_secrets(env):
    client = _client()
    _upload(client)
    client.post("/api/v1/finance/vendors", headers=headers("analyst", "analyst"),
                json={"name": "Apex", "bank_account": "PK36SCBL0000001123456702"})
    assert client.get("/api/v1/admin/export", headers=headers("analyst", "analyst")).status_code == 403
    resp = client.get("/api/v1/admin/export", headers=headers("admin", "admin"))
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(archive.read("data.json"))
    assert data["vendors"][0]["bank_account"] == "PK36SCBL0000001123456702"  # readable for the customer
    assert len(data["documents"]) == 1 and len(data["users"]) == 3
    assert not {"password_hash", "totp_secret", "recovery_codes"} & set(data["users"][0])
    assert [n for n in archive.namelist() if n.startswith("files/")] == [f"files/{data['documents'][0]['id']}_invoice.pdf"]
    assert archive.read(f"files/{data['documents'][0]['id']}_invoice.pdf") == PDF


def test_workspace_deletion_needs_confirmation_and_removes_everything(env):
    client = _client()
    doc_id = _upload(client)
    run_audit(env, doc_id)
    with Session(env) as db:
        key = db.get(Document, doc_id).s3_key
    admin = headers("admin", "admin")
    wrong = client.post("/api/v1/admin/workspace/delete", headers=admin,
                        json={"organisation_name": "Not it", "password": "admin-pass-123"})
    assert wrong.status_code == 400
    assert client.post("/api/v1/admin/workspace/delete", headers=admin,
                       json={"organisation_name": "Org", "password": "wrong"}).status_code == 403
    assert client.post("/api/v1/admin/workspace/delete", headers=admin,
                       json={"organisation_name": "Org", "password": "admin-pass-123"}).status_code == 204
    with Session(env) as db:
        assert db.get(Organisation, "org1") is None
        assert db.query(User).count() == 0 and db.query(Document).count() == 0 and db.query(Vendor).count() == 0
        for table in ("audits", "violations", "extractions", "document_fingerprints"):
            assert db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0
        # Only the append-only activity log remains, ending with the deletion itself.
        assert db.query(AuditLog).order_by(AuditLog.seq.desc()).first().action == "workspace.delete"
    with pytest.raises(Exception):
        storage.download(key)
    assert client.get("/api/v1/auth/me", headers=admin).status_code == 401  # sessions are gone with the users
