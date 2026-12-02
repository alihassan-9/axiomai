"""Email intake through the Postmark inbound webhook."""
import base64
import os

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.models import Audit, AuditLog, AuditStatus, Document, InboundEmail, Organisation
from app.services import audit_runner, email_intake
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401

DEMO = os.path.join(os.path.dirname(__file__), "..", "demo_data")
PASSWORD = "webhook-password-0123456789abcdef"
AUTH = ("postmark", PASSWORD)


@pytest.fixture
def intake(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "postmark_inbound_address", "abc123@inbound.postmarkapp.com")
    monkeypatch.setattr(settings, "postmark_webhook_user", "postmark")
    monkeypatch.setattr(settings, "postmark_webhook_password", PASSWORD)
    dispatched: list[str] = []

    async def fake_dispatch(audit_id: str) -> None:
        dispatched.append(audit_id)

    monkeypatch.setattr("app.api.v1.intake.dispatch", fake_dispatch)
    client = _client()
    address = client.get("/api/v1/intake/email", headers=headers("analyst", "analyst")).json()["address"]
    token = address.split("+", 1)[1].split("@", 1)[0]
    return client, token, dispatched


def _pdf(name: str = "overcharge_invoice.pdf") -> bytes:
    with open(os.path.join(DEMO, name), "rb") as fh:
        return fh.read()


def _attachment(name: str, data: bytes, content_type: str = "application/pdf", **extra) -> dict:
    return {"Name": name, "Content": base64.b64encode(data).decode(), "ContentType": content_type,
            "ContentLength": len(data), **extra}


def _email(token: str, attachments: list[dict], message_id: str = "msg-1") -> dict:
    return {"MessageID": message_id, "MailboxHash": token, "From": "billing@vendor.example",
            "FromFull": {"Email": "billing@vendor.example", "Name": "Vendor Billing"},
            "Subject": "Invoice 4471", "Attachments": attachments}


def test_address_is_per_workspace_and_stable(intake):
    client, token, _ = intake
    view = client.get("/api/v1/intake/email", headers=headers("analyst", "analyst")).json()
    assert view["enabled"] is True
    assert view["address"] == f"abc123+{token}@inbound.postmarkapp.com"
    assert len(token) == 24


def test_emailed_invoice_is_stored_and_queued_for_audit(intake, env):  # noqa: F811
    client, token, dispatched = intake
    resp = client.post("/api/v1/intake/postmark", auth=AUTH,
                       json=_email(token, [_attachment("inv-4471.pdf", _pdf())]))
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "processed", "accepted": 1, "rejected": []}
    assert len(dispatched) == 1
    with Session(env) as db:
        audit = db.get(Audit, dispatched[0])
        document = db.get(Document, audit.doc_id)
        assert audit.triggered_by is None and document.uploaded_by is None  # no user is credited
        assert document.filename == "inv-4471.pdf" and document.org_id == "org1"
        actions = set(db.execute(select(AuditLog.action).where(AuditLog.org_id == "org1")).scalars())
        assert {"document.email_intake", "audit.run", "email.received"} <= actions
    recent = client.get("/api/v1/intake/email", headers=headers("analyst", "analyst")).json()["recent"]
    assert recent[0]["sender"] == "billing@vendor.example" and recent[0]["accepted"] == 1


def test_emailed_invoice_is_fully_audited_by_the_worker(intake, env, monkeypatch):  # noqa: F811
    """The whole path: email in, real worker run, overcharge found."""
    client, token, dispatched = intake
    client.post("/api/v1/intake/postmark", auth=AUTH, json=_email(token, [_attachment("inv.pdf", _pdf())]))
    monkeypatch.setattr(audit_runner, "SyncSession", sessionmaker(bind=env))
    audit_runner.execute_audit(dispatched[0])
    with Session(env) as db:
        audit = db.get(Audit, dispatched[0])
        assert audit.status == AuditStatus.completed, audit.error
        assert audit.savings_amount > 0


def test_retry_of_the_same_email_creates_nothing_new(intake, env):  # noqa: F811
    client, token, dispatched = intake
    body = _email(token, [_attachment("inv.pdf", _pdf())])
    assert client.post("/api/v1/intake/postmark", auth=AUTH, json=body).json()["status"] == "processed"
    again = client.post("/api/v1/intake/postmark", auth=AUTH, json=body)
    assert again.status_code == 200 and again.json()["status"] == "duplicate"
    assert len(dispatched) == 1
    with Session(env) as db:
        assert len(db.execute(select(InboundEmail)).scalars().all()) == 1


def test_bad_attachments_are_rejected_with_reasons(intake):
    client, token, dispatched = intake
    attachments = [
        _attachment("notes.txt", b"hello", "text/plain"),
        _attachment("fake.pdf", b"not really a pdf", "application/pdf"),
        _attachment("logo.png", b"\x89PNG\r\n\x1a\nxxxx", "image/png", ContentID="logo@sig"),
        {"Name": "broken.pdf", "Content": "@@not-base64@@", "ContentType": "application/pdf"},
    ]
    resp = client.post("/api/v1/intake/postmark", auth=AUTH, json=_email(token, attachments)).json()
    assert resp["status"] == "no_invoices" and resp["accepted"] == 0 and dispatched == []
    reasons = {r["name"]: r["reason"] for r in resp["rejected"]}
    assert "Unsupported type" in reasons["notes.txt"]
    assert "does not match" in reasons["fake.pdf"]
    assert reasons["logo.png"] == "inline image in the email body"
    assert reasons["broken.pdf"] == "attachment could not be decoded"


def test_octet_stream_pdf_is_accepted_by_extension(intake):
    client, token, dispatched = intake
    att = _attachment("Invoice.PDF", _pdf(), "application/octet-stream")
    assert client.post("/api/v1/intake/postmark", auth=AUTH, json=_email(token, [att])).json()["accepted"] == 1


def test_webhook_requires_credentials(intake):
    client, token, dispatched = intake
    body = _email(token, [_attachment("inv.pdf", _pdf())])
    assert client.post("/api/v1/intake/postmark", json=body).status_code == 401
    assert client.post("/api/v1/intake/postmark", auth=("postmark", "wrong"), json=body).status_code == 401
    assert dispatched == []


def test_unknown_mailbox_gets_403_so_postmark_stops_retrying(intake):
    client, _, dispatched = intake
    resp = client.post("/api/v1/intake/postmark", auth=AUTH,
                       json=_email("not-a-real-token", [_attachment("inv.pdf", _pdf())]))
    assert resp.status_code == 403 and dispatched == []


def test_rotating_the_address_cuts_off_the_old_one(intake, env):  # noqa: F811
    client, old, dispatched = intake
    assert client.post("/api/v1/intake/email/rotate", headers=headers("analyst", "analyst")).status_code == 403
    rotated = client.post("/api/v1/intake/email/rotate", headers=headers("admin", "admin"))
    assert rotated.status_code == 200
    new = rotated.json()["address"].split("+", 1)[1].split("@", 1)[0]
    assert new != old
    body = _email(old, [_attachment("inv.pdf", _pdf())])
    assert client.post("/api/v1/intake/postmark", auth=AUTH, json=body).status_code == 403
    body = _email(new, [_attachment("inv.pdf", _pdf())], message_id="msg-2")
    assert client.post("/api/v1/intake/postmark", auth=AUTH, json=body).json()["accepted"] == 1


def test_disabled_server_hides_the_webhook(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "postmark_inbound_address", "")
    client = _client()
    assert client.post("/api/v1/intake/postmark", auth=AUTH, json={}).status_code == 404
    view = client.get("/api/v1/intake/email", headers=headers("analyst", "analyst")).json()
    assert view == {"enabled": False, "address": "", "recent": []}
    with Session(env) as db:
        assert db.get(Organisation, "org1").inbound_token is None  # no address issued while disabled


def test_mailbox_hash_falls_back_to_recipient_list():
    assert email_intake.mailbox_hash({"ToFull": [{"Email": "x+abc@y", "MailboxHash": "abc"}]}) == "abc"
    assert email_intake.mailbox_hash({"MailboxHash": "", "ToFull": []}) == ""


def test_production_requires_a_strong_webhook_password():
    from app.core.config import Settings
    from tests.conftest import PRODUCTION
    base = {**PRODUCTION, "postmark_inbound_address": "a@inbound.postmarkapp.com"}
    with pytest.raises(ValueError, match="POSTMARK_WEBHOOK_PASSWORD"):
        Settings(**base, postmark_webhook_password="short")
    Settings(**base, postmark_webhook_password="z" * 30)  # strong enough: no error
