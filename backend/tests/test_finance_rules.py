"""Unit tests: dates, tax IDs, text matching, adjustments in the math audit, new extraction fields."""
from datetime import date

import pytest

from app.agents.extraction import deterministic_parse
from app.agents.math_audit import audit_invoice
from app.finance.dates import parse_date
from app.finance.taxids import validate_tax_id
from app.finance.text import normalize_name, references_similar


@pytest.mark.parametrize("text,order,expected,ambiguous", [
    ("2026-05-14", "DMY", date(2026, 5, 14), False),
    ("14/05/2026", "DMY", date(2026, 5, 14), False),
    ("05/14/2026", "DMY", date(2026, 5, 14), False),   # month first is the only valid reading
    ("03/04/2026", "DMY", date(2026, 4, 3), True),
    ("03/04/2026", "MDY", date(2026, 3, 4), True),
    ("14.05.26", "DMY", date(2026, 5, 14), False),
    ("14 May 2026", "DMY", date(2026, 5, 14), False),
    ("May 14, 2026", "DMY", date(2026, 5, 14), False),
    ("31/02/2026", "DMY", None, False),                # impossible date
    ("soon", "DMY", None, False),
])
def test_parse_date(text, order, expected, ambiguous):
    assert parse_date(text, order) == (expected, ambiguous)


@pytest.mark.parametrize("value,jurisdiction,valid", [
    ("GB 980 7806 84", "GB", True),        # HMRC example with a valid check sum
    ("GB980780685", "GB", False),          # one digit changed
    ("27AAPFU0939F1ZV", "IN", True),       # GSTIN with valid check character
    ("27AAPFU0939F1ZA", "IN", False),
    ("1234567-8", "PK", True),             # NTN format
    ("12-3456789", "US", True),            # EIN format
    ("ABC", "PK", False),
])
def test_tax_id_validation(value, jurisdiction, valid):
    assert validate_tax_id(value, jurisdiction)[0] is valid


def test_tax_id_unknown_jurisdiction():
    assert validate_tax_id("123", "ZZ") == (None, "")


def test_name_normalisation_and_references():
    assert normalize_name("Apex Industrial Parts (Pvt.) Ltd.") == "apex industrial parts"
    assert references_similar("INV-1001", "INV-1001A")
    assert references_similar("INV-1001", "INV-1007")
    assert not references_similar("INV-1001", "INV-1001")
    assert not references_similar("INV-1001", "PO-55")


# ------------------------------------------------ math with adjustments
def _inv(**kw):
    base = {"line_items": [{"description": "x", "quantity": 1, "unit_price": 100, "line_total": 100}],
            "subtotal": 100, "tax_rate": 0.1, "tax_amount": 9.0, "grand_total": 99.0}
    base.update(kw)
    return base


def test_discount_before_tax_reconciles():
    findings, savings = audit_invoice(_inv(discount_amount=10))
    assert findings == [] and savings == 0.0


def test_discount_without_extraction_is_still_flagged():
    findings, _ = audit_invoice(_inv())  # the old false positive, when no discount is known
    assert {f["code"] for f in findings} == {"MATH_TAX", "MATH_TOTAL"}


def test_shipping_taxed_or_untaxed_both_reconcile():
    taxed = _inv(discount_amount=None, shipping_amount=20, tax_amount=12.0, grand_total=132.0)
    untaxed = _inv(discount_amount=None, shipping_amount=20, tax_amount=10.0, grand_total=130.0)
    assert audit_invoice(taxed)[0] == []
    assert audit_invoice(untaxed)[0] == []


def test_withholding_net_total_accepted():
    findings, _ = audit_invoice(_inv(discount_amount=10, withholding_amount=4.5, grand_total=94.5))
    assert findings == []


def test_wrong_total_with_adjustments_is_critical():
    findings, savings = audit_invoice(_inv(discount_amount=10, grand_total=120.0))
    total = next(f for f in findings if f["code"] == "MATH_TOTAL")
    assert total["severity"] == "critical" and "discount" in total["citation"]
    assert savings == 21.0


def test_every_math_finding_has_a_code():
    findings, _ = audit_invoice({"line_items": [{"description": "x", "quantity": None, "unit_price": 1}]})
    assert findings and all(f.get("code") for f in findings)


# ------------------------------------------------ new extraction fields
INVOICE_TEXT = """Indus Office Supplies (Pvt) Ltd
NTN: 1234567-8
Invoice Number: IOS-2026-0042
Invoice Date: 14/05/2026
Due Date: 13/06/2026
PO Number: PO-7781
PO Box 445, Lahore
Paper A4 box 10 PKR 1,200.00 PKR 12,000.00
Subtotal: PKR 12,000.00
Discount: (600.00)
Freight: 400.00
Sales Tax (18%): 2,124.00
Withholding Tax (4.5%): 540.00
Grand Total: PKR 13,384.00
IBAN: PK36 SCBL 0000 0011 2345 6702
"""


def test_extracts_finance_fields():
    inv = deterministic_parse(INVOICE_TEXT)
    assert inv["currency"] == "PKR"
    assert inv["vendor_tax_id"] == "1234567-8"
    assert inv["invoice_date"] == "14/05/2026"
    assert inv["due_date"] == "13/06/2026"
    assert inv["po_number"] == "PO-7781"
    assert inv["bank_account"] == "PK36SCBL0000001123456702"
    assert inv["discount_amount"] == 600.0
    assert inv["shipping_amount"] == 400.0
    assert inv["tax_amount"] == 2124.0          # not the withholding line
    assert inv["withholding_amount"] == 540.0
    assert inv["tax_rate"] == 0.18
    assert inv["grand_total"] == 13384.0


def test_extracted_invoice_reconciles_with_adjustments():
    # 12,000 - 600 + 400 = 11,800; 18% of 11,800 = 2,124; total 13,924 gross, 13,384 net of 540 WHT.
    assert audit_invoice(deterministic_parse(INVOICE_TEXT))[0] == []
