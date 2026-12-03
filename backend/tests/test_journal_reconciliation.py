"""Unit tests: journal entry validation and bank reconciliation."""
from app.finance.journal import validate_entry
from app.finance.reconciliation import reconcile

CHART = [{"code": "5000", "name": "Office expenses", "type": "expense", "is_active": True},
         {"code": "1400", "name": "Input sales tax", "type": "asset", "is_active": True},
         {"code": "2000", "name": "Accounts payable", "type": "liability", "is_active": True},
         {"code": "4000", "name": "Sales", "type": "revenue", "is_active": True},
         {"code": "9999", "name": "Old suspense", "type": "asset", "is_active": False}]


def codes(result):
    return sorted(f["code"] for f in result["findings"])


def test_balanced_entry_valid():
    lines = [{"account": "5000", "debit": 100}, {"account": "2000", "credit": 100}]
    assert validate_entry(lines, CHART) == {"valid": True, "debit_total": 100.0, "credit_total": 100.0,
                                            "findings": []}


def test_unbalanced_and_structural_errors():
    lines = [{"account": "5000", "debit": 100, "credit": 5}, {"account": "7777", "credit": 90},
             {"account": "9999", "debit": -1}]
    result = validate_entry(lines, CHART)
    assert not result["valid"]
    assert codes(result) == ["JE_INACTIVE_ACCOUNT", "JE_NEGATIVE", "JE_ONE_SIDED", "JE_ONE_SIDED",
                             "JE_UNBALANCED", "JE_UNKNOWN_ACCOUNT"]


def test_invoice_posting_pattern():
    invoice = {"grand_total": 118.0, "tax_amount": 18.0}
    good = [{"account": "5000", "debit": 100}, {"account": "1400", "debit": 18}, {"account": "2000", "credit": 118}]
    assert validate_entry(good, CHART, invoice)["findings"] == []
    bad = [{"account": "4000", "debit": 118}, {"account": "2000", "credit": 100}, {"account": "5000", "credit": 18}]
    assert codes(validate_entry(bad, CHART, invoice)) == ["JE_NO_EXPENSE", "JE_PAYABLE_MISMATCH",
                                                          "JE_REVENUE_ON_PURCHASE", "JE_TAX_MISMATCH"]


def test_reconciliation_passes_when_everything_matches():
    bank = [{"date": "2026-06-01", "amount": "-500.00", "reference": "INV-100"},
            {"date": "2026-06-03", "amount": "1200", "reference": ""}]
    ledger = [{"date": "2026-06-02", "amount": -500, "reference": "inv 100"},
              {"date": "2026-06-04", "amount": 1200, "reference": "DEP-7"}]
    result = reconcile(bank, ledger)
    assert result["reconciled"] and result["difference"] == 0
    assert [m["rule"] for m in result["matched"]] == ["amount+reference", "amount+date"]


def test_reconciliation_reports_every_gap():
    bank = [{"date": "2026-06-01", "amount": "-500"}, {"date": "2026-06-01", "amount": "-500"},
            {"date": "2026-06-10", "amount": "75.50"}, {"date": "2026-06-11", "amount": "oops"}]
    ledger = [{"date": "2026-06-01", "amount": -500}, {"date": "2026-06-30", "amount": 75.5}]
    result = reconcile(bank, ledger)
    assert not result["reconciled"]
    assert len(result["matched"]) == 1
    assert [u["amount"] for u in result["unmatched_bank"]] == [-500.0, 75.5]   # outside the date window
    assert [u["amount"] for u in result["unmatched_ledger"]] == [75.5]
    assert result["possible_duplicate_bank_lines"] == [{"index": 1, "duplicate_of": 0, "amount": -500.0}]
    assert result["invalid_rows"][0]["problem"] == "amount is not a number"
    assert result["difference"] == -500.0  # bank -924.50 vs ledger -424.50: the duplicate payment


def test_reconciliation_amount_tolerance_is_opt_in():
    bank, ledger = [{"date": "2026-06-01", "amount": "99.99"}], [{"date": "2026-06-01", "amount": 100}]
    assert not reconcile(bank, ledger)["matched"]
    loose = reconcile(bank, ledger, amount_tolerance=0.05)
    assert loose["matched"][0]["rule"] == "near-amount+date" and not loose["reconciled"]  # difference still shown
