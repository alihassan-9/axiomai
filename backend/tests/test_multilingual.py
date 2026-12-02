"""Arabic-Indic digits, Gulf currency symbols and OCR language fallback."""
import types

from app.agents.extraction import deterministic_parse, detect_currency
from app.agents.math_audit import audit_invoice
from app.ai import pdf_text
from app.finance.text import normalize_digits

AR = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

SAMPLE = """GULF TRADING LLC
Invoice Number: INV-2026-0042
Date: 2026-05-14

Description                Qty   Unit Price   Total
Steel brackets               8      30.00     240.00
Cable trays                  2     125.50     251.00

Subtotal: 491.00
VAT (5%): 24.55
Grand Total: 515.55
"""


def test_normalize_digits_arabic_and_persian():
    assert normalize_digits("١٢٣٫٥٠") == "123.50"
    assert normalize_digits("١٬٢٣٤٫٥٠") == "1,234.50"
    assert normalize_digits("۴۵۶") == "456"
    assert normalize_digits("Total: $1,979.94") == "Total: $1,979.94"
    assert normalize_digits("") == ""


def test_arabic_digit_invoice_parses_and_audits_like_ascii():
    """The same invoice written in Arabic-Indic digits must give identical numbers."""
    ascii_inv = deterministic_parse(SAMPLE)
    arabic_inv = deterministic_parse(normalize_digits(SAMPLE.translate(AR)))
    for field in ("invoice_number", "subtotal", "tax_amount", "grand_total", "tax_rate"):
        assert arabic_inv[field] == ascii_inv[field], field
    assert arabic_inv["grand_total"] == 515.55
    assert [i["line_total"] for i in arabic_inv["line_items"]] == [240.0, 251.0]
    findings, overcharge = audit_invoice(arabic_inv)
    assert findings == [] and overcharge == 0


def test_vat_and_gst_labels_are_read_as_tax():
    inv = deterministic_parse(SAMPLE)
    assert inv["tax_amount"] == 24.55 and inv["tax_rate"] == 0.05
    gst = deterministic_parse(SAMPLE.replace("VAT (5%): 24.55", "GST 5%: 24.55"))
    assert gst["tax_amount"] == 24.55 and gst["tax_rate"] == 0.05


def test_vat_registration_number_is_not_a_tax_amount():
    text = "GULF TRADING LLC\nVAT: 100234567\n" + SAMPLE.split("\n", 1)[1]
    inv = deterministic_parse(text)
    assert inv["tax_amount"] == 24.55


def test_cgst_line_is_not_read_as_gst():
    text = SAMPLE.replace("VAT (5%): 24.55", "CGST: 12.28")
    assert deterministic_parse(text)["tax_amount"] is None


def test_persian_digits_invoice_parses():
    inv = deterministic_parse(normalize_digits(SAMPLE.translate(FA)))
    assert inv["grand_total"] == 515.55


def test_gulf_currency_symbols():
    assert detect_currency("Total 515.55 د.إ") == "AED"
    assert detect_currency("الإجمالي 515.55 ر.س") == "SAR"
    assert detect_currency("Total AED 515.55, approx $140") == "AED"  # ISO code wins


def test_extract_text_normalises_digits(monkeypatch):
    monkeypatch.setattr(pdf_text, "_extract_raw", lambda data, ct: ("المجموع ٥١٥٫٥٥", "ocr"))
    assert pdf_text.extract_text(b"x", "image/png") == ("المجموع 515.55", "ocr")


class _TesseractError(Exception):
    pass


def _fake_tesseract(installed: set[str]):
    calls: list[str] = []

    def image_to_string(image, lang="eng"):
        calls.append(lang)
        if any(part not in installed for part in lang.split("+")):
            raise _TesseractError(f"Failed loading language '{lang}'")
        return f"text[{lang}]"

    return types.SimpleNamespace(image_to_string=image_to_string, TesseractError=_TesseractError), calls


def test_ocr_uses_configured_languages(monkeypatch):
    monkeypatch.setattr(pdf_text.settings, "ocr_languages", "eng+ara")
    fake, calls = _fake_tesseract({"eng", "ara"})
    assert pdf_text._ocr(fake, object()) == "text[eng+ara]"
    assert calls == ["eng+ara"]


def test_ocr_falls_back_to_english_when_pack_missing(monkeypatch):
    monkeypatch.setattr(pdf_text.settings, "ocr_languages", "eng+ara")
    fake, calls = _fake_tesseract({"eng"})
    assert pdf_text._ocr(fake, object()) == "text[eng]"
    assert calls == ["eng+ara", "eng"]


def test_ocr_english_only_error_is_not_swallowed(monkeypatch):
    monkeypatch.setattr(pdf_text.settings, "ocr_languages", "eng")
    fake, _ = _fake_tesseract(set())
    try:
        pdf_text._ocr(fake, object())
    except _TesseractError:
        return
    raise AssertionError("expected the OCR error to propagate")
