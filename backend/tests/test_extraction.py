"""Unit tests: deterministic invoice parser."""
from app.agents.extraction import _grounding_confidence, deterministic_parse

SAMPLE = """ACME OFFICE SUPPLIES LTD
123 Commerce Street, Springfield

Invoice Number: INV-2026-0042
Date: 2026-05-14

Description                Qty   Unit Price   Total
Standing desk                2     $450.00    $900.00
Ergonomic chair              4     $210.00    $840.00
Monitor arm                  6      $39.99    $239.94

Subtotal: $1,979.94
Tax (8.25%): $163.35
Grand Total: $2,143.29
"""


def test_header_fields():
    invoice = deterministic_parse(SAMPLE)
    assert invoice["invoice_number"] == "INV-2026-0042"
    assert invoice["invoice_date"].startswith("2026")
    assert invoice["vendor"].startswith("ACME")


def test_totals():
    invoice = deterministic_parse(SAMPLE)
    assert invoice["subtotal"] == 1979.94
    assert invoice["tax_amount"] == 163.35
    assert invoice["grand_total"] == 2143.29
    assert invoice["tax_rate"] == 0.0825


def test_line_items():
    invoice = deterministic_parse(SAMPLE)
    assert len(invoice["line_items"]) == 3
    first = invoice["line_items"][0]
    assert first["quantity"] == 2
    assert first["unit_price"] == 450.00
    assert first["line_total"] == 900.00


def test_grounding_confidence_full():
    invoice = deterministic_parse(SAMPLE)
    assert _grounding_confidence(invoice, SAMPLE) == 1.0


def test_grounding_confidence_penalises_hallucination():
    invoice = deterministic_parse(SAMPLE)
    invoice["grand_total"] = 9999.99  # not present in source text
    assert _grounding_confidence(invoice, SAMPLE) < 1.0


def test_grounding_rejects_substring_matches():
    # Fabricated 45 and 48 must not count as grounded just because 450.00 / 4,815.00 exist.
    text = "Steel pipe 10 x $450.00 = $4,500.00 Subtotal $4,500.00 Total $4,815.00"
    fake = {"line_items": [{"quantity": 1, "unit_price": 45.0, "line_total": 45.0}],
            "subtotal": 4500.0, "tax_amount": None, "grand_total": 48.0}
    assert _grounding_confidence(fake, text) <= 0.2


def test_grounding_scores_quantity():
    invoice = deterministic_parse(SAMPLE)
    invoice["line_items"][0]["quantity"] = 7  # misread quantity, not in the text
    assert _grounding_confidence(invoice, SAMPLE) < 1.0


def test_tax_rate_without_parentheses_not_read_as_amount():
    text = "Vendor: X Ltd\nSubtotal: 400.00\nTax 8.5%: 34.00\nTotal: 434.00\n"
    invoice = deterministic_parse(text)
    assert invoice["tax_amount"] == 34.00
    assert invoice["tax_rate"] == 0.085
