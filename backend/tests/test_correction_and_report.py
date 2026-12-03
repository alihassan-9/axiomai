"""Unit tests: Correction agent safety and Report agent honesty (LLM stubbed out)."""
from app.agents import correction, extraction, math_audit, report
from app.agents.extraction import deterministic_parse

OVERCHARGE_TEXT = """Apex Industrial Parts
Invoice Number: INV-1  Date: 2026-05-11
Steel brackets Hardware 8 $30.00 $285.00
Subtotal: $285.00
Tax (0%): $0.00
Grand Total: $285.00
Note: previous order 8 x $30.00 = $240.00"""

# What a hallucinating LLM "fix" looks like: arithmetic made consistent, using a
# number that does appear in the text, erasing the real $45 overcharge.
ARITHMETIC_FIX = {
    "vendor": "Apex Industrial Parts", "invoice_number": "INV-1", "invoice_date": "2026-05-11",
    "currency": "USD",
    "line_items": [{"description": "Steel brackets", "category": "Hardware", "quantity": 8,
                    "unit_price": 30.0, "line_total": 240.0}],
    "subtotal": 240.0, "tax_rate": 0.0, "tax_amount": 0.0, "grand_total": 240.0,
}


def _audited_state(text: str, confidence: float) -> dict:
    state = {"audit_id": "t", "org_id": "t", "raw_text": text, "retries": 0,
             "invoice": deterministic_parse(text), "extraction_method": "deterministic",
             "extraction_confidence": confidence}
    return math_audit.run(state)


def test_correction_is_only_a_proposal_and_math_result_stands(monkeypatch):
    monkeypatch.setattr(correction.llm, "generate_json", lambda *a, **k: ARITHMETIC_FIX)
    state = _audited_state(OVERCHARGE_TEXT, confidence=0.5)
    assert state["savings_amount"] == 45.0
    state = correction.run(state)

    # The LLM never overrides the symbolic result: official findings and savings are unchanged.
    assert state["savings_amount"] == 45.0
    assert any(f.get("delta") == 45.0 for f in state["math_findings"])
    assert state["verification_status"] == "discrepancies_found"
    # The re-read is stored as a proposal and the audit goes to a human.
    assert state["corrected"] is True
    assert state["review_required"] is True
    proposal = state["proposed_correction"]
    assert proposal["savings_amount"] == 0.0
    assert proposal["invoice"]["line_items"][0]["line_total"] == 240.0


def test_correction_not_attempted_when_confidence_high(monkeypatch):
    called = []
    monkeypatch.setattr(correction.llm, "generate_json", lambda *a, **k: called.append(1))
    state = correction.run(_audited_state(OVERCHARGE_TEXT, confidence=1.0))
    assert not called
    assert not state.get("corrected")
    assert state["savings_amount"] == 45.0


def test_correction_rejected_when_less_grounded(monkeypatch):
    invented = dict(ARITHMETIC_FIX, line_items=[dict(ARITHMETIC_FIX["line_items"][0],
                                                     unit_price=31.11, line_total=248.88)],
                    subtotal=248.88, grand_total=248.88)
    monkeypatch.setattr(correction.llm, "generate_json", lambda *a, **k: invented)
    state = correction.run(_audited_state(OVERCHARGE_TEXT, confidence=0.79))
    assert state["corrected"] is False
    assert "proposed_correction" not in state


def _report(state: dict, monkeypatch) -> str:
    monkeypatch.setattr(report.llm, "generate", lambda *a, **k: None)  # template path
    return report.run(state)["narrative"]


def test_unreadable_document_is_not_reported_as_verified(monkeypatch):
    monkeypatch.setattr(extraction.llm, "generate_json", lambda *a, **k: None)
    state = {"audit_id": "t", "org_id": "t", "raw_text": "", "retries": 0}
    state = math_audit.run(extraction.run(state))
    assert state["math_passed"] is False
    assert state["verification_status"] == "incomplete"
    narrative = _report(state, monkeypatch)
    assert "verified correct" not in narrative
    assert "could NOT be fully verified" in narrative


def test_report_states_proposal_is_not_applied(monkeypatch):
    monkeypatch.setattr(correction.llm, "generate_json", lambda *a, **k: ARITHMETIC_FIX)
    state = correction.run(_audited_state(OVERCHARGE_TEXT, confidence=0.5))
    narrative = _report(state, monkeypatch)
    assert "Detected overcharge: 45.00 USD" in narrative
    assert "Correction PROPOSED (not applied)" in narrative
    assert "HUMAN REVIEW REQUIRED" in narrative


def test_llm_summary_with_invented_number_is_rejected(monkeypatch):
    state = _audited_state(OVERCHARGE_TEXT, confidence=1.0)
    monkeypatch.setattr(report.llm, "generate",
                        lambda *a, **k: "The vendor overcharged by $99.00 on the brackets.")
    state = report.run(state)
    assert state["llm_summary_status"] == "rejected_unverified_numbers"
    assert state["llm_summary"] == ""
    assert "45.00" in state["narrative"]  # the official text is always the deterministic template


def test_llm_summary_with_verified_numbers_is_kept_but_never_replaces_report(monkeypatch):
    state = _audited_state(OVERCHARGE_TEXT, confidence=1.0)
    monkeypatch.setattr(report.llm, "generate",
                        lambda *a, **k: "Line 1 shows a 45.00 overcharge: 8 x 30.00 = 240.00, billed 285.00.")
    state = report.run(state)
    assert state["llm_summary_status"] == "accepted"
    assert state["narrative"].startswith("Audit report for invoice INV-1")
