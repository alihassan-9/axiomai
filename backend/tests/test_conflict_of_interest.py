"""Conflict of interest (vendor vs staff register), encryption of findings, reviews and
log detail, and the API security headers."""
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import crypto
from app.finance import controls, risk
from app.models import Employee, Review, Violation
from tests.test_controls import codes, ctx, invoice
from tests.test_integration import (INVOICE_TEXT, _client, _close_clients, env, headers,  # noqa: F401
                                    run_audit)

BANK = "PK36SCBL0000001123456702"
STAFF = {"name": "Ali Hassan", "employee_code": "E-104", "tax_id": "35202-1234567-1", "bank_account": BANK,
         "active": True}


# ------------------------------------------------ the control
def test_payee_bank_account_of_an_employee_is_flagged_and_masked():
    f, scope = controls.check_conflicts(invoice(bank_account=BANK), None, ctx(employees=[STAFF]))
    assert codes(f) == ["COI_EMPLOYEE_BANK"]
    assert BANK not in f[0]["citation"] and "****6702" in f[0]["citation"] and "E-104" in f[0]["citation"]
    assert f[0]["amount_at_risk"] == 500.0 and scope[0]["status"] == "performed"
    assessment = risk.assess(f, materiality=1000.0, rate=1.0, review_score=60, verification="verified",
                             prior_reasons=[])
    assert assessment["review_required"]  # always goes to a person, whatever the score


def test_vendor_master_details_are_compared_too():
    """The invoice need not show the account: a vendor record set up with it is enough."""
    vendor = {"name": "Apex Industrial Parts", "bank_account": "pk36 scbl 0000 0011 2345 6702", "tax_id": ""}
    assert codes(controls.check_conflicts(invoice(), vendor, ctx(employees=[STAFF]))[0]) == ["COI_EMPLOYEE_BANK"]


def test_tax_id_match_names_a_former_employee():
    former = {**STAFF, "bank_account": "", "active": False}
    f, _ = controls.check_conflicts(invoice(vendor_tax_id="3520212345671"), None, ctx(employees=[former]))
    assert codes(f) == ["COI_EMPLOYEE_TAXID"] and "former employee Ali Hassan" in f[0]["citation"]


def test_vendor_trading_under_an_employees_full_name():
    f, _ = controls.check_conflicts(invoice(vendor="Ali Hassan Traders (Pvt) Ltd"), None, ctx(employees=[STAFF]))
    assert codes(f) == ["COI_EMPLOYEE_NAME"]
    single = {"name": "Ali", "employee_code": "", "tax_id": "", "bank_account": "", "active": True}
    assert controls.check_conflicts(invoice(vendor="Ali Traders"), None, ctx(employees=[single]))[0] == []


def test_unrelated_vendor_and_no_register():
    assert controls.check_conflicts(invoice(bank_account="GB29NWBK60161331926819"), None,
                                    ctx(employees=[STAFF]))[0] == []
    f, scope = controls.check_conflicts(invoice(bank_account=BANK), None, ctx())
    assert f == [] and scope[0]["status"] == "not_performed"


# ------------------------------------------------ register API: admin only, never read back in full
def test_employee_register_is_admin_only_encrypted_and_masked(env):
    client = _client()
    assert client.get("/api/v1/finance/employees", headers=headers("analyst", "analyst")).status_code == 403
    assert client.post("/api/v1/finance/employees", headers=headers("analyst", "analyst"),
                       json=STAFF).status_code == 403
    admin = headers("admin", "admin")
    created = client.post("/api/v1/finance/employees", headers=admin, json=STAFF)
    assert created.status_code == 201
    body = created.json()
    assert body["bank_account_masked"] == "****6702" and "bank_account" not in body and "tax_id" not in body

    # Blank sensitive fields on update keep the stored value (the client never had it).
    updated = client.put(f"/api/v1/finance/employees/{body['id']}", headers=admin,
                         json={"name": "Ali Hassan", "employee_code": "E-104", "tax_id": "", "bank_account": "",
                               "active": False}).json()
    assert updated["active"] is False and updated["bank_account_masked"] == "****6702"

    with env.connect() as conn:
        bank, tax = conn.execute(text("SELECT bank_account, tax_id FROM employees")).one()
        details = conn.execute(text("SELECT detail FROM audit_log WHERE entity = 'employee'")).scalars().all()
    assert bank.startswith(crypto.TEXT_MARKER) and BANK not in bank and "35202" not in tax
    assert len(details) == 2 and all(d.startswith(crypto.TEXT_MARKER) for d in details)
    with Session(env) as db:
        assert db.query(Employee).one().bank_account == BANK
    # The log is still readable and verifiable, and holds only masked numbers.
    log = client.get("/api/v1/admin/audit-log", headers=admin).json()
    assert all(BANK not in str(e["detail"]) for e in log)
    assert client.get("/api/v1/admin/audit-log/verify", headers=admin).json()["valid"] is True


# ------------------------------------------------ end to end: finding, review, ciphertext in the database
def test_audit_paying_an_employee_goes_to_review_and_is_stored_encrypted(env):
    client = _client()
    assert client.post("/api/v1/finance/employees", headers=headers("admin", "admin"), json=STAFF).status_code == 201
    audit_id = run_audit(env, "doc-coi", text=INVOICE_TEXT + f"IBAN: {BANK}\n")
    with Session(env) as db:
        review = db.query(Review).filter_by(audit_id=audit_id).one()
        assert any(r.startswith("COI_EMPLOYEE_BANK") for r in review.reasons)
        assert db.query(Violation).filter_by(audit_id=audit_id).count() >= 1
    with env.connect() as conn:
        reasons = conn.execute(text("SELECT reasons FROM reviews")).scalar()
        explanations = conn.execute(text("SELECT explanation FROM violations")).scalars().all()
    assert reasons.startswith(crypto.TEXT_MARKER) and "Ali Hassan" not in reasons
    assert explanations and all(e.startswith(crypto.TEXT_MARKER) for e in explanations if e)


# ------------------------------------------------ security headers
def test_api_responses_carry_security_headers(env):
    response = _client().get("/api/health")
    h = response.headers
    assert h["strict-transport-security"].startswith("max-age=") and h["x-content-type-options"] == "nosniff"
    assert h["cache-control"] == "no-store" and h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
