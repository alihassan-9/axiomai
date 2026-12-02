"""Unit tests: audit controls (duplicates, vendor, three-way match, tax, dates, anomalies) and risk."""
from datetime import date

from app.finance import controls, risk
from app.finance.controls import empty_context

TODAY = date(2026, 6, 15)


def codes(findings):
    return sorted(f["code"] for f in findings)


def invoice(**kw):
    base = {"vendor": "Apex Industrial Parts", "invoice_number": "INV-100", "invoice_date": "2026-06-10",
            "currency": "USD", "grand_total": 500.0, "tax_rate": None, "tax_amount": None,
            "line_items": [{"description": "Steel brackets", "category": "Hardware", "quantity": 10,
                            "unit_price": 50.0, "line_total": 500.0}]}
    base.update(kw)
    return base


def ctx(**kw):
    c = empty_context(TODAY)
    c.update(kw)
    return c


# ------------------------------------------------ dates
def test_dates_future_due_before_issue_weekend():
    f, _, norm = controls.check_dates(invoice(invoice_date="2026-06-20", due_date="2026-06-01"), ctx())
    assert codes(f) == ["ANOM_WEEKEND", "DATE_DUE_BEFORE_ISSUE", "DATE_FUTURE"]  # 20 June 2026 is a Saturday
    assert norm == {"invoice_date": "2026-06-20", "due_date": "2026-06-01"}


def test_dates_missing_and_stale():
    assert codes(controls.check_dates(invoice(invoice_date=""), ctx())[0]) == ["DATE_MISSING"]
    assert "DATE_STALE" in codes(controls.check_dates(invoice(invoice_date="2025-01-02"), ctx())[0])


# ------------------------------------------------ duplicates
HISTORY = [{"audit_id": "a1", "doc_id": "d1", "vendor": "Apex Industrial Parts Ltd", "invoice_number": "INV100",
            "invoice_date": "2026-06-01", "grand_total": 500.0, "currency": "USD"}]


def test_exact_duplicate_ignores_punctuation_and_legal_suffix():
    f, _ = controls.check_duplicates(invoice(), ctx(history=HISTORY))
    assert codes(f) == ["DUP_EXACT"]


def test_near_duplicate_same_amount_different_number():
    f, _ = controls.check_duplicates(invoice(invoice_number="INV-101"), ctx(history=HISTORY))
    assert codes(f) == ["DUP_NEAR"]


def test_no_duplicate_for_different_amount_outside_window():
    f, _ = controls.check_duplicates(invoice(invoice_number="X-9", grand_total=501.0), ctx(history=HISTORY))
    assert f == []


def test_file_duplicate():
    f, _ = controls.check_duplicates(invoice(), ctx(file_duplicates=["d9"]))
    assert codes(f) == ["DUP_FILE"]


# ------------------------------------------------ vendor master
VENDORS = [{"name": "Apex Industrial Parts", "normalized_name": "apex industrial parts", "tax_id": "1234567-8",
            "bank_account": "PK36SCBL0000001123456702", "country": "PK", "currency": "USD", "status": "approved"}]


def test_vendor_checks():
    assert codes(controls.check_vendor(invoice(), ctx())[0]) == ["VENDOR_NO_MASTER"]
    assert codes(controls.check_vendor(invoice(vendor="Unknown Traders"), ctx(vendors=VENDORS))[0]) == ["VENDOR_UNKNOWN"]
    changed = invoice(bank_account="PK00XXXX0000009999999999", vendor_tax_id="7654321-0", currency="EUR")
    assert codes(controls.check_vendor(changed, ctx(vendors=VENDORS))[0]) == [
        "VENDOR_BANK_CHANGED", "VENDOR_CURRENCY_MISMATCH", "VENDOR_TAXID_MISMATCH"]
    blocked = [dict(VENDORS[0], status="blocked")]
    assert codes(controls.check_vendor(invoice(), ctx(vendors=blocked))[0]) == ["VENDOR_BLOCKED"]
    f, _, vendor = controls.check_vendor(invoice(vendor="APEX INDUSTRIAL PARTS (PVT) LTD"), ctx(vendors=VENDORS))
    assert f == [] and vendor["name"] == "Apex Industrial Parts"


# ------------------------------------------------ three-way match
PO = {"PO7781": {"po_number": "PO-7781", "vendor_name": "Apex Industrial Parts", "currency": "USD",
                 "order_date": "2026-06-01", "status": "open",
                 "lines": [{"description": "Steel brackets", "quantity": 10, "unit_price": 45.0}]}}
GRN = {"PO7781": [{"receipt_number": "GRN-1", "received_date": "2026-06-05",
                   "lines": [{"description": "Steel brackets", "quantity": 8}]}]}


def test_three_way_price_and_receipt_shortfall():
    f, scope, overcharge = controls.check_three_way(invoice(po_number="PO-7781"),
                                                    ctx(purchase_orders=PO, receipts=GRN))
    assert codes(f) == ["GRN_QTY_SHORT", "PO_PRICE_MISMATCH"]
    assert overcharge == 50.0  # 10 x (50 - 45)
    assert scope[0]["status"] == "performed"


def test_three_way_clean_match():
    good = {"PO7781": {**PO["PO7781"], "lines": [{"description": "Steel brackets", "quantity": 10, "unit_price": 50.0}]}}
    full = {"PO7781": [{"lines": [{"description": "steel brackets", "quantity": 10}]}]}
    f, _, overcharge = controls.check_three_way(invoice(po_number="po 7781"), ctx(purchase_orders=good, receipts=full))
    assert f == [] and overcharge == 0.0


def test_three_way_missing_po_and_receipt():
    assert codes(controls.check_three_way(invoice(po_number="PO-1"), ctx())[0]) == ["PO_NOT_FOUND"]
    f, _, _ = controls.check_three_way(invoice(po_number="PO-7781"), ctx(purchase_orders=PO))
    assert "GRN_MISSING" in codes(f)


def test_three_way_po_required_and_out_of_scope():
    required = ctx(settings={**controls.DEFAULT_SETTINGS, "po_required_above": 100})
    assert codes(controls.check_three_way(invoice(), required)[0]) == ["PO_REQUIRED"]
    f, scope, _ = controls.check_three_way(invoice(), ctx())
    assert f == [] and scope[0]["status"] == "not_performed"


def test_three_way_unordered_item_and_over_quantity():
    inv = invoice(po_number="PO-7781", line_items=[
        {"description": "Steel brackets", "quantity": 12, "unit_price": 45.0, "line_total": 540.0},
        {"description": "Gold plated widgets", "quantity": 1, "unit_price": 99.0, "line_total": 99.0}])
    full = {"PO7781": [{"lines": [{"description": "Steel brackets", "quantity": 12}]}]}
    f, _, _ = controls.check_three_way(inv, ctx(purchase_orders=PO, receipts=full))
    assert codes(f) == ["PO_LINE_NOT_ORDERED", "PO_QTY_EXCEEDS_ORDER"]


# ------------------------------------------------ tax
RULES = [{"jurisdiction": "PK", "category": "*", "rate": 0.18, "effective_from": "", "effective_to": ""},
         {"jurisdiction": "PK", "category": "Services", "rate": 0.16, "effective_from": "", "effective_to": ""}]


def test_tax_rate_rules():
    pk = ctx(settings={**controls.DEFAULT_SETTINGS, "jurisdiction": "PK"}, tax_rules=RULES)
    ok = invoice(tax_rate=0.18, tax_amount=90.0, vendor_tax_id="1234567-8")
    assert controls.check_tax(ok, None, pk)[0] == []
    wrong = invoice(tax_rate=0.17, tax_amount=85.0, vendor_tax_id="1234567-8")
    assert codes(controls.check_tax(wrong, None, pk)[0]) == ["TAX_RATE_INVALID"]


def test_tax_id_missing_and_invalid():
    pk = ctx(settings={**controls.DEFAULT_SETTINGS, "jurisdiction": "PK"}, tax_rules=RULES)
    assert codes(controls.check_tax(invoice(tax_rate=0.18, tax_amount=90.0), None, pk)[0]) == ["TAX_ID_MISSING"]
    bad = invoice(tax_rate=0.18, tax_amount=90.0, vendor_tax_id="99")
    assert codes(controls.check_tax(bad, None, pk)[0]) == ["TAX_ID_INVALID"]


def test_tax_rules_absent_is_scope_limit():
    pk = ctx(settings={**controls.DEFAULT_SETTINGS, "jurisdiction": "PK"})
    assert codes(controls.check_tax(invoice(tax_rate=0.18, tax_amount=90.0, vendor_tax_id="1234567-8"),
                                    None, pk)[0]) == ["TAX_NO_RULES"]


# ------------------------------------------------ anomalies
def test_split_invoices_below_threshold():
    settings = {**controls.DEFAULT_SETTINGS, "approval_threshold": 1000.0}
    history = [{"vendor": "Apex Industrial Parts", "invoice_number": "INV-99", "invoice_date": "2026-06-09",
                "grand_total": 600.0, "currency": "USD"}]
    f, _ = controls.check_anomalies(invoice(), ctx(settings=settings, history=history))
    assert "ANOM_SPLIT" in codes(f)


def test_just_below_threshold_and_round_amount():
    settings = {**controls.DEFAULT_SETTINGS, "approval_threshold": 5000.0}
    f, _ = controls.check_anomalies(invoice(grand_total=4900.0), ctx(settings=settings))
    assert {"ANOM_BELOW_THRESHOLD", "ANOM_ROUND_AMOUNT"} <= set(codes(f))


def test_unusual_amount_against_history():
    history = [{"vendor": "Apex Industrial Parts", "grand_total": t, "currency": "USD", "invoice_date": ""}
               for t in (480, 500, 510, 495, 505, 520)]
    f, _ = controls.check_anomalies(invoice(grand_total=4000.0), ctx(history=history))
    assert "ANOM_UNUSUAL_AMOUNT" in codes(f)


def test_thresholds_compare_in_base_currency():
    # 13,384 PKR is about 48 USD: far under a 5,000 USD approval threshold.
    settings = {**controls.DEFAULT_SETTINGS, "approval_threshold": 5000.0, "base_currency": "USD"}
    pkr = invoice(currency="PKR", grand_total=13384.0)
    f, scope = controls.check_anomalies(pkr, ctx(settings=settings, fx_rates={"PKR": 0.0036}))
    assert "ANOM_NEW_VENDOR_LARGE" not in codes(f) and scope[0]["status"] == "performed"
    f, scope = controls.check_anomalies(pkr, ctx(settings=settings))  # no rate: never guess
    assert "ANOM_NEW_VENDOR_LARGE" not in codes(f) and scope[0]["status"] == "partial"
    usd = invoice(grand_total=6000.0)
    assert "ANOM_NEW_VENDOR_LARGE" in codes(controls.check_anomalies(usd, ctx(settings=settings))[0])


def test_po_limit_compares_in_base_currency():
    settings = {**controls.DEFAULT_SETTINGS, "po_required_above": 1000.0}
    pkr = invoice(currency="PKR", grand_total=100000.0)  # 360 USD
    assert controls.check_three_way(pkr, ctx(settings=settings, fx_rates={"PKR": 0.0036}))[0] == []
    eur = invoice(currency="EUR", grand_total=1000.0)
    assert codes(controls.check_three_way(eur, ctx(settings=settings, fx_rates={"EUR": 1.08}))[0]) == ["PO_REQUIRED"]


# ------------------------------------------------ risk and review routing
def test_risk_materiality_and_review():
    findings = [{"code": "MATH_LINE", "kind": "discrepancy", "severity": "high", "amount_at_risk": 45.0},
                {"code": "VENDOR_NO_MASTER", "kind": "unverifiable", "severity": "low"}]
    small = risk.assess([dict(f) for f in findings], materiality=100, rate=1.0, review_score=40,
                        verification="discrepancies_found", prior_reasons=[])
    assert small["score"] == 20 and not small["review_required"]
    big = risk.assess([dict(f) for f in findings], materiality=10, rate=1.0, review_score=40,
                      verification="discrepancies_found", prior_reasons=[])
    assert big["score"] == 30 and big["review_required"]
    assert any("material discrepancy" in r for r in big["review_reasons"])


def test_fx_conversion_drives_materiality():
    f = [{"code": "MATH_LINE", "kind": "discrepancy", "severity": "high", "amount_at_risk": 10_000.0}]
    result = risk.assess(f, materiality=100, rate=0.0036, review_score=99, verification="discrepancies_found",
                         prior_reasons=[])  # 10,000 PKR at 0.0036 USD = 36 USD
    assert f[0]["amount_at_risk_base"] == 36.0 and not f[0]["material"]
    assert not result["review_required"]


def test_overall_status_ignores_low_scope_limits():
    assert risk.overall_status([{"kind": "unverifiable", "severity": "low"}]) == "verified"
    assert risk.overall_status([{"kind": "unverifiable", "severity": "medium"}]) == "incomplete"
    assert risk.overall_status([{"kind": "signal", "severity": "high"}]) == "verified"


def test_always_review_codes():
    f = [{"code": "VENDOR_BANK_CHANGED", "kind": "discrepancy", "severity": "critical", "citation": "x"}]
    assert risk.assess(f, 1e9, 1.0, 100, "discrepancies_found", [])["review_required"]
