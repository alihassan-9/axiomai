"""Security hardening: encryption at rest, the tamper-evident audit log, forced
password change for invited users, and the cross-process vector index lock."""
import hashlib
import os

import pytest
from cryptography.fernet import Fernet
from filelock import FileLock, Timeout
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai import vector_store
from app.core import crypto
from app.core.config import Settings, settings
from app.models import Audit, Vendor
from app.services.storage import storage
from tests.test_integration import _client, _close_clients, env, headers, run_audit  # noqa: F401

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


@pytest.fixture
def keys(monkeypatch):
    """Use explicit keys and restore the key cache afterwards."""
    def use(value: str) -> None:
        monkeypatch.setattr(settings, "data_encryption_keys", value)
        crypto.reset_keys()
    yield use
    monkeypatch.undo()
    crypto.reset_keys()


# ------------------------------------------------ crypto primitives
def test_round_trip_and_legacy_values_pass_through(keys):
    keys(Fernet.generate_key().decode())
    token = crypto.encrypt_text("PK36SCBL0000001123456702")
    assert token.startswith(crypto.TEXT_MARKER) and "PK36" not in token
    assert crypto.decrypt_text(token) == "PK36SCBL0000001123456702"
    assert crypto.decrypt_text("plain value written before encryption") == "plain value written before encryption"
    blob = crypto.encrypt_bytes(PDF)
    assert crypto.is_encrypted_bytes(blob) and b"Catalog" not in blob
    assert crypto.decrypt_bytes(blob) == PDF and crypto.decrypt_bytes(PDF) == PDF


def test_key_rotation_and_wrong_key(keys):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    keys(old)
    token, blob = crypto.encrypt_text("secret"), crypto.encrypt_bytes(PDF)
    keys(f"{new},{old}")  # new key first: it encrypts, the old one still decrypts
    assert crypto.decrypt_text(token) == "secret" and crypto.decrypt_bytes(blob) == PDF
    assert crypto.decrypt_text(crypto.encrypt_text("x")) == "x"
    keys(new)  # old key removed: data it wrote is unreadable, loudly
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_text(token)
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_bytes(blob)


def test_setting_a_real_key_keeps_data_written_with_the_derived_key_readable(keys, monkeypatch):
    keys("")  # development without a key: derived from the JWT key
    old_token = crypto.encrypt_text("PK36SCBL0000001123456702")
    real = Fernet.generate_key().decode()
    keys(real)  # the real key is configured later
    assert crypto.decrypt_text(old_token) == "PK36SCBL0000001123456702"
    new_token = crypto.encrypt_text("new")
    assert Fernet(real.encode()).decrypt(new_token[len(crypto.TEXT_MARKER):].encode()) == b"new"  # real key encrypts
    monkeypatch.setattr(settings, "decrypt_with_derived_key", False)  # after encrypt_at_rest.py
    crypto.reset_keys()
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_text(old_token)
    assert crypto.decrypt_text(new_token) == "new"


def test_production_requires_encryption_and_audit_log_keys():
    from tests.conftest import PRODUCTION
    with pytest.raises(ValueError, match="DATA_ENCRYPTION_KEYS"):
        Settings(**{**PRODUCTION, "data_encryption_keys": ""})
    with pytest.raises(ValueError, match="AUDIT_LOG_HMAC_KEY"):
        Settings(**{**PRODUCTION, "audit_log_hmac_key": ""})
    assert Settings(**{**PRODUCTION, "data_encryption_keys": Fernet.generate_key().decode()})


@pytest.mark.parametrize("override, message", [
    ({"storage_backend": "local"}, "STORAGE_BACKEND"),
    ({"redis_url": "memory://"}, "REDIS_URL"),
    ({"inline_audit_execution": True}, "INLINE_AUDIT_EXECUTION"),
    ({"smtp_host": ""}, "SMTP_HOST"),
    ({"app_public_url": "http://app.example.com"}, "APP_PUBLIC_URL"),
    ({"cors_origins": "https://app.example.com,http://localhost:3000"}, "CORS_ORIGINS"),
    ({"ollama_base_url": "http://34.120.0.10:11434"}, "OLLAMA_BASE_URL"),
    ({"ollama_base_url": "http://models.example.com:11434"}, "OLLAMA_BASE_URL"),
])
def test_production_refuses_launch_blockers(override, message):
    from tests.conftest import PRODUCTION
    with pytest.raises(ValueError, match=message):
        Settings(**{**PRODUCTION, **override})


@pytest.mark.parametrize("url", ["http://ollama:11434", "http://10.0.0.5:11434", "http://localhost:11434",
                                 "https://models.example.com", "http://gpu-1.internal:11434"])
def test_private_or_encrypted_model_addresses_are_accepted(url):
    from tests.conftest import PRODUCTION
    assert Settings(**{**PRODUCTION, "ollama_base_url": url})


# ------------------------------------------------ encrypted at rest, readable through the app
def test_database_holds_ciphertext_for_sensitive_columns(env):
    client = _client()
    assert client.post("/api/v1/finance/vendors", headers=headers("analyst", "analyst"),
                       json={"name": "Indus Traders", "country": "PK", "tax_id": "1234567-8",
                             "bank_account": "PK36SCBL0000001123456702"}).status_code == 201
    audit_id = run_audit(env, "doc-enc")
    with env.connect() as conn:
        tax_id, bank = conn.execute(text("SELECT tax_id, bank_account FROM vendors")).one()
        findings = conn.execute(text("SELECT findings_json FROM audits WHERE id = :i"), {"i": audit_id}).scalar()
    for raw in (tax_id, bank, findings):
        assert raw.startswith(crypto.TEXT_MARKER)
    assert "PK36" not in bank and "Apex" not in findings
    with Session(env) as db:  # the ORM decrypts transparently
        assert db.query(Vendor).one().bank_account == "PK36SCBL0000001123456702"
        assert db.get(Audit, audit_id).findings_json["invoice"]["vendor"] == "Apex Industrial Parts"
    listed = client.get("/api/v1/finance/vendors", headers=headers("analyst", "analyst")).json()
    assert listed[0]["bank_account"] == "PK36SCBL0000001123456702"


def test_legacy_plaintext_rows_still_read(env):
    with env.begin() as conn:
        conn.execute(text("INSERT INTO vendors (id, org_id, name, normalized_name, tax_id, bank_account, country, "
                          "currency, status) VALUES ('v-old', 'org1', 'Old Co', 'old co', '12-3456789', "
                          "'111222333', 'US', 'USD', 'approved')"))
    with Session(env) as db:
        vendor = db.get(Vendor, "v-old")
        assert (vendor.tax_id, vendor.bank_account) == ("12-3456789", "111222333")


def test_uploaded_file_is_encrypted_on_disk_and_served_decrypted(env):
    client = _client()
    analyst = headers("analyst", "analyst")
    resp = client.post("/api/v1/documents/upload", headers=analyst, files={"file": ("inv.pdf", PDF, "application/pdf")})
    assert resp.status_code == 201, resp.text
    doc = resp.json()
    with Session(env) as db:
        key = db.execute(text("SELECT s3_key FROM documents WHERE id = :i"), {"i": doc["id"]}).scalar()
    on_disk = storage.download_raw(key)
    assert crypto.is_encrypted_bytes(on_disk) and b"Catalog" not in on_disk
    url = client.get(f"/api/v1/documents/{doc['id']}/preview", headers=analyst).json()["url"]
    served = client.get(url)
    assert served.status_code == 200 and served.content == PDF
    assert served.headers["content-type"] == "application/pdf"
    assert "no-store" in served.headers["cache-control"]


# ------------------------------------------------ tamper-evident audit log
def _verify(client):
    resp = client.get("/api/v1/admin/audit-log/verify", headers=headers("admin", "admin"))
    assert resp.status_code == 200
    return resp.json()


def _make_entries(client, n=3):
    for i in range(n):
        assert client.post("/api/v1/finance/vendors", headers=headers("analyst", "analyst"),
                           json={"name": f"Vendor {i}"}).status_code == 201


def test_chain_is_valid_and_linked(env):
    client = _client()
    _make_entries(client)
    result = _verify(client)
    assert result == {"valid": True, "entries_checked": 3, "legacy_unchained": 0, "head_seq": 3, "first_break": None}
    log = client.get("/api/v1/admin/audit-log", headers=headers("admin", "admin")).json()
    by_seq = {e["seq"]: e for e in log}
    assert by_seq[1]["prev_hash"] == "" and by_seq[2]["prev_hash"] == by_seq[1]["entry_hash"]
    assert by_seq[3]["prev_hash"] == by_seq[2]["entry_hash"]


def test_altered_entry_is_detected(env):
    client = _client()
    _make_entries(client)
    with env.begin() as conn:
        conn.execute(text("UPDATE audit_log SET detail = '{\"name\": \"Someone else\"}' WHERE seq = 2"))
    result = _verify(client)
    assert result["valid"] is False and result["first_break"]["seq"] == 2
    assert "altered" in result["first_break"]["reason"]


def test_deleted_entries_are_detected(env):
    client = _client()
    _make_entries(client)
    with env.begin() as conn:
        conn.execute(text("DELETE FROM audit_log WHERE seq = 2"))
    assert _verify(client)["first_break"]["seq"] == 2
    with env.begin() as conn:
        conn.execute(text("DELETE FROM audit_log WHERE seq = 3"))
        conn.execute(text("DELETE FROM audit_log WHERE seq = 2"))
    result = _verify(client)  # only the tail is gone: the chain head still remembers it
    assert result["valid"] is False and "removed from the end" in result["first_break"]["reason"]


def test_recomputed_chain_without_the_key_is_rejected(env):
    client = _client()
    _make_entries(client, 1)
    with env.begin() as conn:
        forged = hashlib.sha256(b"forged").hexdigest()
        conn.execute(text("UPDATE audit_log SET action = 'vendor.forged', entry_hash = :h"), {"h": forged})
        conn.execute(text("UPDATE audit_chain_heads SET last_hash = :h"), {"h": forged})
    assert _verify(client)["valid"] is False


def test_legacy_entries_are_counted_not_failed(env):
    with env.begin() as conn:
        conn.execute(text("INSERT INTO audit_log (id, org_id, action, entity, entity_id, ip_address, detail, "
                          "prev_hash, entry_hash) VALUES ('old', 'org1', 'legacy', '', '', '', '{}', '', '')"))
    client = _client()
    _make_entries(client, 1)
    result = _verify(client)
    assert result["valid"] is True and result["legacy_unchained"] == 1 and result["entries_checked"] == 1


def test_verify_is_admin_only(env):
    client = _client()
    assert client.get("/api/v1/admin/audit-log/verify", headers=headers("analyst", "analyst")).status_code == 403


# ------------------------------------------------ forced password change
def test_invited_user_must_change_temporary_password(env):
    client = _client()
    invite = client.post("/api/v1/admin/users/invite", headers=headers("admin", "admin"),
                         json={"email": "new@example.com", "full_name": "New", "role": "analyst"})
    assert invite.status_code == 201
    temp = invite.json()["temporary_password"]
    login = client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": temp}).json()
    assert login["password_change_required"] is True
    auth = {"Authorization": f"Bearer {login['access_token']}"}
    blocked = client.get("/api/v1/audit", headers=auth)
    assert blocked.status_code == 403 and blocked.json()["detail"] == "Password change required"
    assert client.get("/api/v1/auth/me", headers=auth).json()["must_change_password"] is True
    assert client.put("/api/v1/auth/me", headers=auth,
                      json={"password": temp, "current_password": temp}).status_code == 422  # must differ
    changed = client.put("/api/v1/auth/me", headers=auth,
                         json={"password": "a-real-password-1", "current_password": temp})
    assert changed.status_code == 200
    # Changing the password ends every other session: the old token is dead, the new one works.
    assert client.get("/api/v1/audit", headers=auth).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}).status_code == 401
    new_auth = {"Authorization": f"Bearer {changed.json()['tokens']['access_token']}"}
    assert client.get("/api/v1/audit", headers=new_auth).status_code == 200
    again = client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": "a-real-password-1"})
    assert again.json()["password_change_required"] is False


# ------------------------------------------------ vector index lock
def test_index_writes_wait_for_another_process_lock():
    store = vector_store.OrgVectorStore("org-lock")
    other = FileLock(os.path.join(store._dir, ".index.lock"))  # stands in for a Celery worker holding the index
    other.acquire()
    try:
        store._file_lock.timeout = 0.2
        with pytest.raises(Timeout):
            store.add_document("doc-x", "Policy text about travel expenses and approvals. " * 5)
    finally:
        other.release()
    assert store.add_document("doc-x", "Policy text about travel expenses and approvals. " * 5) > 0
    assert store.search("travel expenses")
