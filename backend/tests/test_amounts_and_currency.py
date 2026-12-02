"""Unit tests: amount parsing (formats, negatives) and currency detection."""
from app.agents.extraction import _to_number, deterministic_parse, detect_currency


def test_to_number_formats():
    assert _to_number("$1,979.94") == 1979.94
    assert _to_number("1.234,56") == 1234.56          # European format
    assert _to_number("1 234,56") == 1234.56
    assert _to_number("€10,00") == 10.00
    assert _to_number("1,234") == 1234.0              # thousands separator
    assert _to_number("(45.00)") == -45.00            # accounting negative
    assert _to_number("45.00-") == -45.00
    assert _to_number("-45.00") == -45.00
    assert _to_number("2026-05-14") is None           # a date is not an amount
    assert _to_number("n/a") is None


def test_detect_currency():
    assert detect_currency("Total due: PKR 12,500") == "PKR"
    assert detect_currency("Grand Total: €1.200,00") == "EUR"
    assert detect_currency("Grand Total: $656.53") == "USD"
    assert detect_currency("Total Rs. 12,500") == ""  # "Rs" alone is ambiguous


def test_european_invoice_parses():
    text = ("Euro GmbH\nInvoice No: EU-1\nDate: 14.05.2026\n"
            "Widget 2 €10,00 €20,00\n"
            "Subtotal: €20,00\nTax (19%): €3,80\nTotal: €23,80\n")
    invoice = deterministic_parse(text)
    assert invoice["currency"] == "EUR"
    assert invoice["line_items"][0]["unit_price"] == 10.00
    assert invoice["line_items"][0]["line_total"] == 20.00
    assert invoice["subtotal"] == 20.00
    assert invoice["tax_rate"] == 0.19
    assert invoice["tax_amount"] == 3.80
    assert invoice["grand_total"] == 23.80


def test_credit_line_parses_negative():
    text = "Vendor: X\nReturned widget 1 $10.00 -10.00\nSubtotal: 0.00\nTotal: 0.00\n"
    invoice = deterministic_parse(text)
    assert invoice["line_items"][0]["line_total"] == -10.00
