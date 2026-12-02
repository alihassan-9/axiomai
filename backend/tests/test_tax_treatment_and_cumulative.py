"""Unit tests: tax exemptions, zero rating, reverse charge, and cumulative PO matching."""
from datetime import date

import pytest
from pydantic import ValidationError

from app.agents import math_audit
from app.agents.extraction import detect_tax_treatment
from app.api.v1.finance import TaxRuleIn
from app.finance import controls
from app.finance.controls import empty_context

TODAY = date(2026, 6, 15)

GB_RULES = [
    {"jurisdiction": "GB", "category": "*", "rate": 0.20, "treatment": "standard"},
    {"jurisdiction": "GB", "category": "Books", "rate": 0.0, "treatment": "zero_rated"},
    {"jurisdiction": "GB", "category": "Insurance", "rate": 0.0, "treatment": "exempt"},
    {"jurisdiction": "GB", "category": "*", "rate": 0.20, "treatment": "reverse_charge"},
]
UK_VENDOR = {"name": "London Paper Co", "country": "GB", "currency": "GBP", "status": "approved"}
DE_VENDOR = {"name": "Euro Parts GmbH", "country": "DE", "currency": "EUR", "status": "approved"}


def codes(findings):
    return sorted(f["code"] for f in findings)


def gb_ctx(**kw):
    c = empty_context(TODAY)
    c["settings"].update(jurisdiction="GB", base_currency="GBP")
    c.update({"tax_rules": GB_RULES, "vendors": [UK_VENDOR, DE_VENDOR], **kw})
    return c


def line(desc, category, qty, price):
    return {"description": desc, "category": category, "quantity": qty, "unit_price": price,
            "line_total": round(qty * price, 2)}


def mixed(tax):
    items = [line("Printer paper", "Office", 10, 5.0), line("Atlas", "Books", 2, 15.0)]
    return {"vendor": "London Paper Co", "vendor_tax_id": "GB980780684", "invoice_date": "2026-06-09",
            "currency": "GBP", "line_items": items,
            "subtotal": 80.0, "tax_rate": 0.20, "tax_amount": tax, "grand_total": 80.0 + tax}


# ------------------------------------------------ exemptions and zero rating
def test_exempt_categories_need_an_explicit_nil_rule():
    inv = mixed(10.0)
    assert controls.exempt_categories(inv, UK_VENDOR, gb_ctx()) == {"books": "zero_rated"}
    # A category with a nil rule and a specific standard rule stays taxable.
    rules = GB_RULES + [{"jurisdiction": "GB", "category": "Books", "rate": 0.05, "treatment": "standard"}]
    assert controls.exempt_categories(inv, UK_VENDOR, gb_ctx(tax_rules=rules)) == {}


def test_mixed_invoice_taxed_on_taxable_lines_only_reconciles():
    inv = mixed(10.0)
    # Without the tax rules the arithmetic cannot know the books are zero-rated: this is
    # the false MATH_TAX that the taxable-lines base removes.
    assert "MATH_TAX" in codes(math_audit.audit_invoice(inv)[0])
    assert codes(math_audit.audit_invoice(inv, ["books"])[0]) == []
    assert codes(controls.check_tax(inv, UK_VENDOR, gb_ctx())[0]) == []


def test_tax_on_zero_rated_lines_is_flagged_with_the_excess():
    findings, _ = controls.check_tax(mixed(16.0), UK_VENDOR, gb_ctx())
    assert codes(findings) == ["TAX_CHARGED_ON_EXEMPT"]
    assert findings[0]["delta"] == 6.0 and findings[0]["amount_at_risk"] == 6.0


def test_tax_on_wholly_exempt_invoice():
    inv = {"vendor": "London Paper Co", "vendor_tax_id": "GB980780684", "invoice_date": "2026-06-09", "currency": "GBP",
           "line_items": [line("Contents insurance", "Insurance", 1, 400.0)], "subtotal": 400.0,
           "tax_rate": 0.20, "tax_amount": 80.0, "grand_total": 480.0}
    findings, _ = controls.check_tax(inv, UK_VENDOR, gb_ctx())
    assert codes(findings) == ["TAX_CHARGED_ON_EXEMPT"] and findings[0]["amount_at_risk"] == 80.0


def test_freight_may_be_taxed_on_a_mixed_invoice():
    inv = {**mixed(13.0), "shipping_amount": 15.0, "grand_total": 108.0}  # 20% of (50 + 15)
    assert codes(controls.check_tax(inv, UK_VENDOR, gb_ctx())[0]) == []


def test_unsupported_exemption_claim():
    inv = {"vendor": "London Paper Co", "vendor_tax_id": "GB980780684", "invoice_date": "2026-06-09", "currency": "GBP",
           "line_items": [line("Printer paper", "Office", 10, 5.0)], "subtotal": 50.0, "tax_rate": None,
           "tax_amount": None, "grand_total": 50.0, "tax_treatment": "exempt"}
    assert codes(controls.check_tax(inv, UK_VENDOR, gb_ctx())[0]) == ["TAX_EXEMPTION_UNSUPPORTED"]
    inv["line_items"] = [line("Atlas", "Books", 2, 25.0)]
    assert codes(controls.check_tax(inv, UK_VENDOR, gb_ctx())[0]) == []


# ------------------------------------------------ reverse charge
def eu_invoice(tax=None, treatment=""):
    return {"vendor": "Euro Parts GmbH", "vendor_tax_id": "DE123456789", "invoice_date": "2026-06-10", "currency": "EUR",
            "line_items": [line("Consultancy", "Services", 4, 150.0)], "subtotal": 600.0,
            "tax_rate": 0.19 if tax else None, "tax_amount": tax, "grand_total": 600.0 + (tax or 0),
            "tax_treatment": treatment}


def test_reverse_charge_applies_only_to_foreign_vendors():
    assert controls.reverse_charge_rules(eu_invoice(), DE_VENDOR, gb_ctx())
    assert not controls.reverse_charge_rules(eu_invoice(), UK_VENDOR, gb_ctx())
    assert not controls.reverse_charge_rules(eu_invoice(), None, gb_ctx())  # vendor country unknown
    no_home = gb_ctx()
    no_home["settings"]["jurisdiction"] = ""
    assert not controls.reverse_charge_rules(eu_invoice(), DE_VENDOR, no_home)


def test_reverse_charge_outcomes_and_self_assessed_amount():
    ok, scope = controls.check_tax(eu_invoice(treatment="reverse_charge"), DE_VENDOR, gb_ctx())
    assert ok == []
    assert "self-accounts 20% on 600.00 = 120.00" in scope[0]["detail"]
    charged, _ = controls.check_tax(eu_invoice(tax=114.0), DE_VENDOR, gb_ctx())
    assert codes(charged) == ["TAX_REVERSE_CHARGE_CHARGED"] and charged[0]["amount_at_risk"] == 114.0
    silent, _ = controls.check_tax(eu_invoice(), DE_VENDOR, gb_ctx())
    assert codes(silent) == ["TAX_REVERSE_CHARGE_NOTICE"] and silent[0]["kind"] == "signal"


def test_reverse_charge_rule_limited_to_a_category():
    rules = [r for r in GB_RULES if r["treatment"] != "reverse_charge"] + [
        {"jurisdiction": "GB", "category": "Services", "rate": 0.20, "treatment": "reverse_charge"}]
    goods = {**eu_invoice(), "line_items": [line("Bearings", "Hardware", 4, 150.0)]}
    assert not controls.reverse_charge_rules(goods, DE_VENDOR, gb_ctx(tax_rules=rules))
    assert controls.reverse_charge_rules(eu_invoice(), DE_VENDOR, gb_ctx(tax_rules=rules))


def test_detect_tax_treatment():
    assert detect_tax_treatment("Reverse charge: customer to account for VAT") == "reverse_charge"
    assert detect_tax_treatment("Steuerschuldnerschaft des Leistungsempfaengers") == "reverse_charge"
    assert detect_tax_treatment("Zero-rated supply of books") == "zero_rated"
    assert detect_tax_treatment("This is a VAT exempt supply") == "exempt"
    assert detect_tax_treatment("Exempt from sales tax under section 4") == "exempt"
    assert detect_tax_treatment("Tax exemptions do not apply. Total due") == ""
    assert detect_tax_treatment("Plain invoice, VAT 20%") == ""


def test_tax_rule_api_validation():
    assert TaxRuleIn(jurisdiction="GB", category="Books", rate=0, treatment="zero_rated").treatment == "zero_rated"
    with pytest.raises(ValidationError):
        TaxRuleIn(jurisdiction="GB", category="Books", rate=0.2, treatment="exempt")
    with pytest.raises(ValidationError):
        TaxRuleIn(jurisdiction="GB", rate=0, treatment="reverse_charge")
    with pytest.raises(ValidationError):
        TaxRuleIn(jurisdiction="GB", rate=0.2, treatment="deferred")


# ------------------------------------------------ cumulative PO matching
PO = {"po_number": "PO-7", "vendor_name": "Apex Industrial Parts", "currency": "USD", "order_date": "2026-06-01",
      "status": "open", "lines": [{"description": "Steel brackets", "quantity": 10, "unit_price": 30.0}]}


def po_invoice(number, qty, price=30.0):
    return {"vendor": "Apex Industrial Parts", "invoice_number": number, "invoice_date": "2026-06-10",
            "currency": "USD", "po_number": "PO-7", "subtotal": qty * price,
            "line_items": [line("Steel brackets", "Hardware", qty, price)], "grand_total": qty * price}


def po_ctx(*earlier, received=10, **kw):
    history = [{**po_invoice(n, q), "doc_id": f"d-{n}", "audit_id": f"a-{n}"} for n, q in earlier]
    return {**empty_context(TODAY), "purchase_orders": {"PO7": PO}, "history": history,
            "receipts": {"PO7": [{"lines": [{"description": "Steel brackets", "quantity": received}]}]}, **kw}


def test_cumulative_quantity_value_and_receipt():
    findings, scope, _ = controls.check_three_way(po_invoice("B", 6), po_ctx(("A", 5)))
    assert codes(findings) == ["GRN_CUMULATIVE_SHORT", "PO_CUMULATIVE_QTY", "PO_VALUE_EXCEEDED"]
    by = {f["code"]: f for f in findings}
    assert by["PO_CUMULATIVE_QTY"]["amount_at_risk"] == 30.0  # one box over the order
    assert by["PO_VALUE_EXCEEDED"]["actual"] == 330.0 and by["PO_VALUE_EXCEEDED"]["expected"] == 300.0
    assert "1 earlier invoice(s)" in scope[0]["detail"]


def test_cumulative_within_order_is_clean_and_single_overrun_keeps_its_code():
    assert codes(controls.check_three_way(po_invoice("B", 6), po_ctx(("A", 4)))[0]) == []
    # On its own the invoice exceeds the order: the per-invoice code, not the cumulative one.
    assert "PO_CUMULATIVE_QTY" not in codes(controls.check_three_way(po_invoice("B", 12), po_ctx(("A", 4)))[0])


def test_receipts_cover_order_but_not_invoiced_to_date():
    findings, _, _ = controls.check_three_way(po_invoice("B", 3), po_ctx(("A", 4), received=6))
    assert codes(findings) == ["GRN_CUMULATIVE_SHORT"]


def test_duplicates_are_not_counted_as_consumption():
    # Same vendor and number: a resubmission, reported as DUP_EXACT elsewhere.
    assert codes(controls.check_three_way(po_invoice("B", 6), po_ctx(("B", 6)))[0]) == []
    # Byte-identical file.
    ctx = po_ctx(("A", 6), file_duplicates=["d-A"])
    assert codes(controls.check_three_way(po_invoice("B", 6), ctx)[0]) == []


def test_price_tolerance_applies_to_po_value():
    ctx = po_ctx(("A", 5))
    ctx["settings"]["price_tolerance_pct"] = 5.0
    findings, _, _ = controls.check_three_way(po_invoice("B", 5, price=31.0), ctx)  # 150 + 155 = 305 <= 315
    assert "PO_VALUE_EXCEEDED" not in codes(findings)
