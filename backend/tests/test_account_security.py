"""Account security: two-factor sign-in, login lockout, password reset, ending
sessions, workspace-wide 2FA, and plan limits (invoices per month, seats)."""
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.core import plans, totp
from app.models import Organisation, User
from tests.test_integration import _client, _close_clients, env, headers  # noqa: F401

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def _register(client, email: str, password: str = "first-password-1") -> dict:
    resp = client.post("/api/v1/auth/register", json={"organisation_name": f"Org {email}", "full_name": "Owner",
                                                      "email": email, "password": password})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _login(client, email: str, password: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _turn_on_2fa(client, auth) -> tuple[str, list[str]]:
    secret = client.post("/api/v1/auth/2fa/setup", headers=auth).json()["secret"]
    enabled = client.post("/api/v1/auth/2fa/enable", headers=auth, json={"code": totp.code_at(secret)})
    assert enabled.status_code == 200, enabled.text
    return secret, enabled.json()["recovery_codes"]


# ------------------------------------------------ one-time codes (RFC 6238 test vectors)
def test_totp_matches_the_standard():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # ASCII "12345678901234567890", RFC 6238 appendix B
    assert totp.code_at(secret, 59) == "287082"
    assert totp.code_at(secret, 1111111109) == "081804"
    assert totp.matching_step(secret, "287082", 59 + 30) == 1  # previous step still accepted (clock drift)
    assert totp.matching_step(secret, "287082", 59 + 90) is None
    assert totp.matching_step(secret, "12345", 59) is None


# ------------------------------------------------ two-factor sign-in
def test_two_factor_sign_in_codes_and_recovery_codes(env):
    client = _client()
    auth = _register(client, "mfa@example.com")
    secret, recovery = _turn_on_2fa(client, auth)
    assert len(recovery) == 8

    step = _login(client, "mfa@example.com", "first-password-1").json()
    assert step["mfa_required"] is True and step["access_token"] == "" and step["mfa_token"]
    # The mfa token is not a session.
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {step['mfa_token']}"}).status_code == 401

    code = totp.code_at(secret, time.time() + 30)  # next 30-second code (the current one was used to enable)
    ok = client.post("/api/v1/auth/2fa/verify", json={"mfa_token": step["mfa_token"], "code": code})
    assert ok.status_code == 200 and ok.json()["access_token"]
    again = _login(client, "mfa@example.com", "first-password-1").json()
    replay = client.post("/api/v1/auth/2fa/verify", json={"mfa_token": again["mfa_token"], "code": code})
    assert replay.status_code == 401  # a code works once

    used = client.post("/api/v1/auth/2fa/verify", json={"mfa_token": again["mfa_token"], "code": recovery[0]})
    assert used.status_code == 200  # lost phone: a recovery code signs in
    third = _login(client, "mfa@example.com", "first-password-1").json()
    assert client.post("/api/v1/auth/2fa/verify",
                       json={"mfa_token": third["mfa_token"], "code": recovery[0]}).status_code == 401
    with Session(env) as db:
        stored = db.query(User).filter_by(email="mfa@example.com").one()
        assert recovery[1] not in str(stored.recovery_codes)  # only hashes are stored


def test_wrong_codes_lock_the_account_too(env):
    client = _client()
    auth = _register(client, "guess@example.com")
    _turn_on_2fa(client, auth)
    mfa_token = _login(client, "guess@example.com", "first-password-1").json()["mfa_token"]
    for _ in range(5):
        assert client.post("/api/v1/auth/2fa/verify", json={"mfa_token": mfa_token, "code": "000000"}).status_code == 401
    assert client.post("/api/v1/auth/2fa/verify", json={"mfa_token": mfa_token, "code": "000000"}).status_code == 429


# ------------------------------------------------ lockout
def test_login_lockout_counts_unknown_addresses_the_same_way(env):
    client = _client()
    _register(client, "locked@example.com", "right-password-1")
    for _ in range(5):
        assert _login(client, "locked@example.com", "wrong-password").status_code == 401
        assert _login(client, "nobody@example.com", "wrong-password").status_code == 401
    # Locked now, even with the right password, and an unknown address looks identical.
    assert _login(client, "locked@example.com", "right-password-1").status_code == 429
    assert _login(client, "nobody@example.com", "whatever").status_code == 429


# ------------------------------------------------ password reset
def test_password_reset_is_single_use_and_ends_every_session(env, monkeypatch):
    client = _client()
    _register(client, "reset@example.com", "old-password-1")
    old_session = _login(client, "reset@example.com", "old-password-1").json()
    sent: list[tuple[str, str]] = []

    async def fake_send(to, subject, body):
        sent.append((to, body))
        return True

    monkeypatch.setattr("app.api.v1.auth.send_email", fake_send)
    asked = client.post("/api/v1/auth/password-reset/request", json={"email": "reset@example.com"})
    unknown = client.post("/api/v1/auth/password-reset/request", json={"email": "ghost@example.com"})
    assert asked.status_code == unknown.status_code == 202 and asked.json() == unknown.json()
    assert len(sent) == 1 and sent[0][0] == "reset@example.com"
    token = sent[0][1].split("token=")[1].split()[0]

    assert client.post("/api/v1/auth/password-reset/confirm",
                       json={"token": token, "password": "new-password-2"}).status_code == 204
    assert client.post("/api/v1/auth/password-reset/confirm",
                       json={"token": token, "password": "another-pass-3"}).status_code == 400  # single use
    assert _login(client, "reset@example.com", "old-password-1").status_code == 401
    assert _login(client, "reset@example.com", "new-password-2").status_code == 200
    # Sessions from before the reset are over (a thief's stolen tokens included).
    assert client.get("/api/v1/auth/me",
                      headers={"Authorization": f"Bearer {old_session['access_token']}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": old_session["refresh_token"]}).status_code == 401


def test_reset_requests_are_limited_per_address(env, monkeypatch):
    client = _client()
    sent: list[str] = []

    async def fake_send(to, subject, body):
        sent.append(to)
        return True

    monkeypatch.setattr("app.api.v1.auth.send_email", fake_send)
    _register(client, "spam@example.com")
    for _ in range(6):
        assert client.post("/api/v1/auth/password-reset/request", json={"email": "spam@example.com"}).status_code == 202
    assert len(sent) == 3


def test_logout_everywhere(env):
    client = _client()
    first = _register(client, "everywhere@example.com")
    second = {"Authorization": f"Bearer {_login(client, 'everywhere@example.com', 'first-password-1').json()['access_token']}"}
    assert client.post("/api/v1/auth/logout-everywhere", headers=first).status_code == 204
    assert client.get("/api/v1/auth/me", headers=first).status_code == 401
    assert client.get("/api/v1/auth/me", headers=second).status_code == 401


# ------------------------------------------------ workspace requires 2FA
def test_workspace_can_require_two_factor(env):
    client = _client()
    admin = headers("admin", "admin")
    assert client.put("/api/v1/admin/security", headers=admin, json={"require_2fa": True}).status_code == 409
    _turn_on_2fa(client, admin)
    assert client.put("/api/v1/admin/security", headers=admin, json={"require_2fa": True}).json()["require_2fa"]
    analyst = headers("analyst", "analyst")
    blocked = client.get("/api/v1/audit", headers=analyst)
    assert blocked.status_code == 403 and blocked.json()["detail"] == "Two-factor sign-in required"
    _turn_on_2fa(client, analyst)  # setup and enable stay reachable
    assert client.get("/api/v1/audit", headers=analyst).status_code == 200
    assert client.get("/api/v1/audit", headers=admin).status_code == 200


# ------------------------------------------------ plan limits
def test_monthly_invoice_limit_and_seat_limit(env, monkeypatch):
    monkeypatch.setitem(plans.PLANS, "trial", plans.Plan("Trial", 1, 3))
    client = _client()
    analyst = headers("analyst", "analyst")
    upload = lambda: client.post("/api/v1/documents/upload", headers=analyst,  # noqa: E731
                                 files={"file": ("a.pdf", PDF, "application/pdf")})
    assert upload().status_code == 201
    over = upload()
    assert over.status_code == 402 and "1 invoices a month" in over.json()["detail"]
    seats = client.post("/api/v1/admin/users/invite", headers=headers("admin", "admin"),
                        json={"email": "fourth@example.com", "full_name": "Fourth", "role": "analyst"})
    assert seats.status_code == 402  # three users already
    usage = client.get("/api/v1/admin/usage", headers=headers("admin", "admin")).json()
    assert (usage["invoices_this_month"], usage["invoice_limit"], usage["seats_used"]) == (1, 1, 3)


def test_ended_trial_falls_back_to_free(env):
    with Session(env) as db:
        db.get(Organisation, "org1").trial_ends_at = datetime.now(UTC) - timedelta(days=1)
        db.commit()
    usage = _client().get("/api/v1/admin/usage", headers=headers("admin", "admin")).json()
    assert usage["plan_tier"] == "free" and usage["invoice_limit"] == plans.PLANS["free"].invoices_per_month


@pytest.mark.parametrize("tier, ends, expected", [
    ("trial", None, "trial"), ("trial", datetime(2000, 1, 1, tzinfo=UTC), "free"),
    ("professional", None, "professional"), ("unknown", None, "free")])
def test_effective_plan(tier, ends, expected):
    assert plans.effective_plan(tier, ends) == expected
