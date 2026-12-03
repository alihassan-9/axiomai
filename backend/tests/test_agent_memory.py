"""Agent memory end to end: real database, real worker path, two audits in a row."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Audit, Violation
from tests.test_integration import _close_clients, env, run_audit  # noqa: F401


def _invoice(number: str, date: str, quantity: int, iban: str) -> str:
    total = f"{quantity * 30:.2f}"
    return f"""Apex Industrial Parts
Invoice Number: {number}
Invoice Date: {date}
Steel brackets (box of 50) Hardware {quantity} $30.00 ${total}
Subtotal: ${total}
Tax (0%): $0.00
Grand Total: ${total}
IBAN: {iban}
"""


def test_memory_learns_from_a_clean_audit_and_catches_a_new_bank_account(env):  # noqa: F811
    first = run_audit(env, "doc-a", _invoice("INV-100", "2026-05-10", 8, "PK36SCBL0000001123456702"))
    with Session(env) as db:
        clean = db.get(Audit, first).findings_json
    # No serious finding, so memory may learn this vendor's bank account from it.
    assert not [f for f in clean["math_findings"] + clean["control_findings"] if f["severity"] in ("high", "critical")]

    second = run_audit(env, "doc-b", _invoice("INV-101", "2026-06-10", 9, "PK11ABCD0000009999888877"))
    with Session(env) as db:
        audit = db.get(Audit, second)
        data = audit.findings_json
        persisted = db.execute(select(Violation.detail_json).where(Violation.audit_id == second)).scalars().all()

    assert [f["code"] for f in data["investigation_findings"]] == ["MEM_BANK_NEW"]
    assert "****6702" in data["investigation_findings"][0]["citation"]  # identifiers stay masked
    assert data["investigation"]["trusted_invoices"] == 1
    assert data["review_required"]
    assert "MEM_BANK_NEW" in {v["code"] for v in persisted}
    agents = [d["agent"] for d in data["orchestration"]["decisions"]]
    assert agents.index("investigator") < agents.index("risk") < agents.index("report")
