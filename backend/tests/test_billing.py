"""Online payments: Paddle webhook signature checks and plan changes."""
import hashlib
import hmac
import json
import time

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.models import AuditLog, Organisation
from app.services import billing
from tests.conftest import PRODUCTION
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401

SECRET = "pdl_ntfset_test_secret_0123456789"
STARTER, PRO = "pri_starter", "pri_professional"


@pytest.fixture
def paddle(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "paddle_client_token", "test_client_token")
    monkeypatch.setattr(settings, "paddle_webhook_secret", SECRET)
    monkeypatch.setattr(settings, "paddle_price_starter", STARTER)
    monkeypatch.setattr(settings, "paddle_price_professional", PRO)
    return _client(), env


def _signed(body: bytes, ts: int | None = None, secret: str = SECRET) -> dict[str, str]:
    ts = int(time.time()) if ts is None else ts
    h1 = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return {"Paddle-Signature": f"ts={ts};h1={h1}", "Content-Type": "application/json"}


def _event(status: str = "active", price: str = PRO, sub: str = "sub_1", occurred: str = "2026-12-02T10:00:00Z",
           org: str = "org1", user: str = "admin", event_type: str = "subscription.updated") -> bytes:
    return json.dumps({
        "event_id": f"evt_{sub}_{status}_{occurred}", "event_type": event_type, "occurred_at": occurred,
        "data": {"id": sub, "status": status, "items": [{"price": {"id": price}}],
                 "custom_data": {"org_id": org, "user_id": user}},
    }).encode()


def _post(client, body: bytes, **kw):
    return client.post("/api/v1/billing/paddle", content=body, headers=_signed(body, **kw))


def _org(engine) -> Organisation:
    with Session(engine) as db:
        return db.get(Organisation, "org1")


def test_signature_accepts_valid_and_rejects_tampering():
    body = b'{"a":1}'
    header = _signed(body)["Paddle-Signature"]
    assert billing.verify_signature(body, header, SECRET)
    assert not billing.verify_signature(b'{"a":2}', header, SECRET)
    assert not billing.verify_signature(body, header, "another-secret-value")
    assert not billing.verify_signature(body, "", SECRET)
    assert not billing.verify_signature(body, "ts=abc;h1=00", SECRET)


def test_signature_rejects_old_timestamp_and_accepts_rotation():
    body = b"{}"
    old = _signed(body, ts=int(time.time()) - 3600)["Paddle-Signature"]
    assert not billing.verify_signature(body, old, SECRET)
    ts = int(time.time())
    good = _signed(body, ts=ts)["Paddle-Signature"].split(";h1=")[1]
    assert billing.verify_signature(body, f"ts={ts};h1=deadbeef;h1={good}", SECRET)


def test_paid_subscription_upgrades_and_cancel_downgrades(paddle):
    client, engine = paddle
    assert _post(client, _event("active", PRO, event_type="subscription.created")).json()["outcome"] == "applied"
    org = _org(engine)
    assert (org.plan_tier, org.billing_status, org.trial_ends_at) == ("professional", "active", None)
    usage = client.get("/api/v1/admin/usage", headers=headers("admin", "admin")).json()
    assert usage["plan_tier"] == "professional" and usage["billing_status"] == "active"

    _post(client, _event("canceled", PRO, occurred="2026-12-03T10:00:00Z"))
    assert _org(engine).plan_tier == "free"
    with Session(engine) as db:
        actions = [a.action for a in db.query(AuditLog).filter_by(org_id="org1")]
    assert actions.count("billing.plan_change") == 2


def test_replayed_and_out_of_order_events_change_nothing(paddle):
    client, engine = paddle
    _post(client, _event("active", PRO, occurred="2026-12-02T10:00:00Z"))
    _post(client, _event("canceled", PRO, occurred="2026-12-04T10:00:00Z"))
    # An older "active" arriving late must not undo the cancellation.
    assert _post(client, _event("active", PRO, occurred="2026-12-03T10:00:00Z")).json()["outcome"] == "stale"
    assert _post(client, _event("canceled", PRO, occurred="2026-12-04T10:00:00Z")).json()["outcome"] == "stale"
    assert _org(engine).plan_tier == "free"


def test_old_subscription_ending_does_not_downgrade_new_one(paddle):
    client, engine = paddle
    _post(client, _event("canceled", STARTER, sub="sub_old", occurred="2026-12-01T10:00:00Z"))
    _post(client, _event("active", PRO, sub="sub_new", occurred="2026-12-02T10:00:00Z"))
    assert _post(client, _event("canceled", STARTER, sub="sub_old",
                                occurred="2026-12-03T10:00:00Z")).json()["outcome"] == "stale"
    assert _org(engine).plan_tier == "professional"


def test_second_live_subscription_is_not_attached(paddle):
    client, engine = paddle
    _post(client, _event("active", PRO, sub="sub_1"))
    assert _post(client, _event("active", STARTER, sub="sub_2",
                                occurred="2026-12-03T10:00:00Z")).json()["outcome"] == "second_subscription"
    assert _org(engine).billing_subscription_id == "sub_1"


@pytest.mark.parametrize("org,user,outcome", [
    ("no-such-org", "admin", "unknown_workspace"),
    ("org1", "analyst", "unknown_payer"),  # only an admin of the workspace can subscribe it
    ("org1", "nobody", "unknown_payer"),
])
def test_payment_must_come_from_an_admin_of_the_workspace(paddle, org, user, outcome):
    client, engine = paddle
    assert _post(client, _event(org=org, user=user)).json()["outcome"] == outcome
    assert _org(engine).plan_tier == "trial"


def test_unknown_price_and_unsigned_requests_are_refused(paddle):
    client, engine = paddle
    assert _post(client, _event(price="pri_other")).json()["outcome"] == "unknown_price"
    body = _event()
    assert client.post("/api/v1/billing/paddle", content=body).status_code == 401
    assert client.post("/api/v1/billing/paddle", content=body,
                       headers=_signed(body, secret="wrong-secret-0123456789")).status_code == 401
    assert _org(engine).plan_tier == "trial"


def test_config_hides_payments_until_configured(env):  # noqa: F811
    client = _client()
    assert client.get("/api/v1/billing/config", headers=headers("admin", "admin")).json()["enabled"] is False
    assert client.post("/api/v1/billing/paddle", content=b"{}").status_code == 404


def test_config_exposes_public_checkout_settings(paddle):
    client, _ = paddle
    cfg = client.get("/api/v1/billing/config", headers=headers("admin", "admin")).json()
    assert cfg == {"enabled": True, "environment": "sandbox", "client_token": "test_client_token",
                   "prices": {"starter": STARTER, "professional": PRO}}


def test_production_refuses_payments_without_webhook_secret():
    with pytest.raises(ValueError, match="PADDLE_WEBHOOK_SECRET"):
        Settings(**PRODUCTION, paddle_client_token="live_token", paddle_webhook_secret="")
    Settings(**PRODUCTION, paddle_client_token="live_token", paddle_webhook_secret=SECRET,
             paddle_environment="production")
