"""Real-world layouts: a public broadcast invoice (FCC Public Inspection File), a
statement with a previous balance, a table with an ID column, a non-invoice form,
and the speed fixes that keep a real invoice from taking minutes.

The fixtures in tests/fixtures/real are public records published by the FCC:
KRIV (FOX 26 Houston) invoice 1337280-1 and a station disclosure form.
"""
import os

import httpx
import pytest

from app.agents import extraction, orchestrator
from app.agents.extraction import _amount_only_items, _items_from_tables, _letterhead_vendor, deterministic_parse
from app.agents.math_audit import audit_invoice, verification_status
from app.ai import llm
from app.ai.pdf_text import extract_text

REAL = os.path.join(os.path.dirname(__file__), "fixtures", "real")


def _read(name: str) -> tuple[bytes, str]:
    with open(os.path.join(REAL, name), "rb") as fh:
        data = fh.read()
    return data, extract_text(data, "application/pdf")[0]


@pytest.fixture(scope="module")
def kriv():
    data, text = _read("kriv_invoice_1337280-1.pdf")
    return data, text, deterministic_parse(text, data)


# ------------------------------------------------ the real KRIV invoice
def test_kriv_header_fields_are_read(kriv):
    _, _, inv = kriv
    assert inv["vendor"] == "KRIV"                      # not "Page 1 of 4"
    assert inv["invoice_number"] == "1337280-1"
    assert inv["invoice_date"] == "02/25/24"           # "Invoice Date 02/25/24", no colon
    assert inv["currency"] == "USD"


def test_kriv_totals_and_commission(kriv):
    _, _, inv = kriv
    assert inv["subtotal"] == 14085.00                 # Gross Total
    assert inv["discount_amount"] == 2112.75           # Agency Commission (15%)
    assert inv["grand_total"] == 11972.25              # Net Amount Due


def test_kriv_every_spot_is_a_line(kriv):
    _, _, inv = kriv
    lines = inv["line_items"]
    assert len(lines) == 25                            # "Aired Spots 25"
    assert round(sum(i["line_total"] for i in lines), 2) == 14085.00
    assert all(i["amount_only"] and i["quantity"] is None for i in lines)
    assert lines[0]["line_total"] == 85.00 and "MF 4a-430a" in lines[0]["description"]
    assert lines[-1]["line_total"] == 1200.00


def test_kriv_audits_clean_and_verified(kriv):
    _, _, inv = kriv
    findings, overcharge = audit_invoice(inv)
    assert findings == [] and overcharge == 0
    assert verification_status(findings) == "verified"


def test_kriv_overbilled_spot_is_caught(kriv):
    """The same invoice with one spot billed $100 more than the stated gross."""
    _, text, _ = kriv
    tampered = text.replace("$1,200.00", "$1,300.00")
    inv = deterministic_parse(tampered)
    # The lines no longer add up to the stated gross, so the one-amount-per-row parse
    # is refused rather than trusted, and the audit stays incomplete (sent to a person).
    assert inv["line_items"] == []
    findings, _ = audit_invoice(inv)
    assert verification_status(findings) == "incomplete"


# ------------------------------------------------ other layouts
STATEMENT = """INVOICE
CONTOSO LTD.
Contoso Headquarters INVOICE: INV-100
123 456th St DATE: 11/15/2019
QUANTITY DESCRIPTION UNIT PRICE TOTAL
1 Consulting services 100.00 $100.00
SUBTOTAL $100.00
SALES TAX $10.00
TOTAL $110.00
PREVIOUS BALANCE $500.00
TOTAL DUE $610.00
"""


def test_previous_balance_is_not_part_of_this_invoice():
    inv = deterministic_parse(STATEMENT)
    assert inv["vendor"] == "CONTOSO LTD."              # "INVOICE" is a title, not the vendor
    assert inv["invoice_number"] == "INV-100"           # "INVOICE: INV-100"
    assert inv["grand_total"] == 110.00
    assert inv["previous_balance"] == 500.00 and inv["amount_due"] == 610.00
    findings, _ = audit_invoice(inv)
    assert not [f for f in findings if f["code"] == "MATH_TOTAL"]


def test_previous_balance_without_a_matching_total_is_left_alone():
    text = STATEMENT.replace("TOTAL $110.00\n", "")
    assert deterministic_parse(text)["grand_total"] == 610.00


def test_table_header_maps_columns_and_ignores_ids():
    rows = [["Product ID", "Product Name", "Quantity", "Unit Price"],
            ["56", "Gnocchi di nonna Alice", "4", "30.4"]]
    [item] = _items_from_tables(rows)
    assert item["description"] == "Gnocchi di nonna Alice"
    assert (item["quantity"], item["unit_price"], item["line_total"]) == (4.0, 30.4, None)


def test_vendor_skips_titles_page_numbers_and_labels():
    assert _letterhead_vendor(["Page 1 of 4", "INVOICE", "Remit Address:", "KRIV Invoice # 1337280-1"]) == "KRIV"
    assert _letterhead_vendor(["Invoice", "Order ID: 10295", "Customer ID: VINET"]) == ""  # unknown, not a guess


def test_amount_only_lines_must_reconcile():
    lines = ["Line Description Rate", "Spot one", "KRIV $100.00", "Spot two", "KRIV $50.00"]
    assert len(_amount_only_items(lines, {"subtotal": 150.0, "grand_total": None})) == 2
    assert _amount_only_items(lines, {"subtotal": 999.0, "grand_total": None}) == []


# ------------------------------------------------ not an invoice
def test_disclosure_form_is_reported_as_not_an_invoice():
    data, text = _read("fcc_disclosure_form.pdf")
    findings, _ = audit_invoice(deterministic_parse(text, data))
    codes = [f["code"] for f in findings]
    assert codes[0] == "DATA_NOT_INVOICE"            # the plain explanation leads
    assert {"DATA_NO_LINES", "DATA_TOTAL_MISSING"} <= set(codes)  # stable codes still emitted
    assert verification_status(findings) == "incomplete"
    real, _ = audit_invoice(deterministic_parse(_read("kriv_invoice_1337280-1.pdf")[1]))
    assert "DATA_NOT_INVOICE" not in {f["code"] for f in real}


def test_confidence_is_not_full_without_line_items():
    text = "ACME LTD\nInvoice No: 7\nTotal: $50.00\n"
    inv = deterministic_parse(text)
    assert inv["line_items"] == []
    assert extraction._grounding_confidence(inv, text) == 0.5


# ------------------------------------------------ speed
def test_model_is_skipped_when_the_reading_reconciles(kriv, monkeypatch):
    data, text, _ = kriv
    calls = []
    monkeypatch.setattr(extraction.llm, "generate_json", lambda *a, **k: calls.append(1))
    state = extraction.run({"raw_text": text, "pdf_bytes": data, "content_type": "application/pdf"})
    assert calls == [] and state["extraction_method"] == "deterministic"
    extraction.run({"raw_text": STATEMENT.replace("TOTAL $110.00", "TOTAL $111.00"), "pdf_bytes": None,
                    "content_type": "text/plain"})
    assert calls == [1]  # a reading that does not reconcile still gets a second opinion


def test_unreachable_model_is_not_retried_on_every_call(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_enabled", True)
    monkeypatch.setattr(llm, "_unreachable_until", 0.0)
    attempts = []

    def refuse(*a, **k):
        attempts.append(1)
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", refuse)  # llm imports httpx lazily: patch the module itself
    assert llm.generate("a") is None and llm.generate("b") is None and llm.generate_json("c") is None
    assert attempts == [1]


def test_only_the_reader_sees_the_document_bytes(kriv, monkeypatch):
    data, text, _ = kriv
    seen: dict[str, bool] = {}
    for spec in orchestrator.AGENTS:
        original = spec.module.run

        def spy(state, _name=spec.name, _run=original):
            seen[_name] = dict.__contains__(state, "pdf_bytes")
            return _run(state)

        monkeypatch.setattr(spec.module, "run", spy)
    monkeypatch.setattr(orchestrator, "publish_progress", lambda *a, **k: None)
    final = orchestrator.run_pipeline({"audit_id": "t", "org_id": "t", "doc_id": "t", "raw_text": text,
                                       "pdf_bytes": data, "content_type": "application/pdf",
                                       "policies": [], "retries": 0, "context": {}})
    assert final["orchestration"]["engine"] == "coordinator"
    assert seen.pop("extraction") is True    # the reader gets the document
    assert not any(seen.values())            # no other agent ever holds it
    assert final["pdf_bytes"] == data        # and the caller still has it
    assert final["verification_status"] == "verified"
