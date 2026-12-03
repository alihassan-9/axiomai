"""Catalogue of finding codes: the stable public vocabulary of the audit.

Codes are part of the finance baseline: reports, the review queue, exports and
the ground-truth evaluation key on them. Do not rename or remove a code without
review (see docs/FINANCE_BASELINE.md); add new ones instead.

kind:
  discrepancy  - the evidence disagrees with itself or with the books
  unverifiable - a check could not run because data is missing
  signal       - a risk indicator for human judgement, not proof of an error
"""
from typing import NamedTuple


class Code(NamedTuple):
    category: str
    kind: str
    severity: str
    title: str


CODES: dict[str, Code] = {
    # Arithmetic (math_audit)
    "MATH_LINE": Code("math", "discrepancy", "high", "Line total is not quantity x unit price"),
    "MATH_SUBTOTAL": Code("math", "discrepancy", "high", "Subtotal is not the sum of line totals"),
    "MATH_TAX": Code("math", "discrepancy", "high", "Tax amount is not base x stated rate"),
    "MATH_TOTAL": Code("math", "discrepancy", "critical", "Grand total does not reconcile"),
    "DATA_NO_LINES": Code("math", "unverifiable", "high", "No line items could be read"),
    "DATA_LINE_INCOMPLETE": Code("math", "unverifiable", "high", "Line is missing quantity or unit price"),
    "DATA_LINE_TOTAL_MISSING": Code("math", "unverifiable", "medium", "Line has no stated total"),
    "DATA_TAX_RATE_MISSING": Code("math", "unverifiable", "medium", "Tax charged with no stated rate"),
    "DATA_TOTAL_MISSING": Code("math", "unverifiable", "high", "No grand total found"),
    "DATA_TOTAL_UNVERIFIABLE": Code("math", "unverifiable", "high", "No subtotal or complete lines"),
    "DATA_NOT_INVOICE": Code("math", "unverifiable", "high", "Document does not look like an invoice"),
    # Duplicates
    "DUP_FILE": Code("duplicate", "discrepancy", "critical", "Identical file already submitted"),
    "DUP_EXACT": Code("duplicate", "discrepancy", "critical", "Same vendor and invoice number already audited"),
    "DUP_NEAR": Code("duplicate", "signal", "high", "Possible duplicate: same vendor and amount"),
    # Vendor master data
    "VENDOR_NO_MASTER": Code("vendor", "unverifiable", "low", "No vendor master data configured"),
    "VENDOR_MISSING": Code("vendor", "unverifiable", "high", "No vendor name found on the document"),
    "VENDOR_UNKNOWN": Code("vendor", "discrepancy", "medium", "Vendor not in vendor master"),
    "VENDOR_BLOCKED": Code("vendor", "discrepancy", "critical", "Vendor is blocked"),
    "VENDOR_PENDING": Code("vendor", "signal", "medium", "Vendor onboarding not complete"),
    "VENDOR_TAXID_MISMATCH": Code("vendor", "discrepancy", "high", "Tax ID differs from vendor master"),
    "VENDOR_BANK_CHANGED": Code("vendor", "discrepancy", "critical", "Bank account differs from vendor master"),
    "VENDOR_CURRENCY_MISMATCH": Code("vendor", "signal", "medium", "Invoice currency differs from vendor currency"),
    # Three-way match
    "PO_REQUIRED": Code("matching", "discrepancy", "high", "No PO reference although one is required"),
    "PO_NOT_FOUND": Code("matching", "discrepancy", "high", "Referenced PO does not exist"),
    "PO_CLOSED": Code("matching", "discrepancy", "high", "Referenced PO is closed or cancelled"),
    "PO_VENDOR_MISMATCH": Code("matching", "discrepancy", "high", "Invoice vendor differs from PO vendor"),
    "PO_CURRENCY_MISMATCH": Code("matching", "discrepancy", "high", "Invoice currency differs from PO currency"),
    "PO_LINE_NOT_ORDERED": Code("matching", "discrepancy", "high", "Invoiced item not on the PO"),
    "PO_PRICE_MISMATCH": Code("matching", "discrepancy", "high", "Unit price differs from the PO"),
    "PO_QTY_EXCEEDS_ORDER": Code("matching", "discrepancy", "high", "Invoiced quantity exceeds ordered"),
    "GRN_MISSING": Code("matching", "discrepancy", "high", "No goods receipt for the PO"),
    "GRN_QTY_SHORT": Code("matching", "discrepancy", "high", "Invoiced quantity exceeds quantity received"),
    # Cumulative matching: this invoice together with earlier invoices against the same PO
    "PO_CUMULATIVE_QTY": Code("matching", "discrepancy", "high", "Quantity invoiced to date exceeds ordered"),
    "PO_VALUE_EXCEEDED": Code("matching", "discrepancy", "high", "Value invoiced to date exceeds the PO value"),
    "GRN_CUMULATIVE_SHORT": Code("matching", "discrepancy", "high", "Quantity invoiced to date exceeds received"),
    # Tax
    "TAX_NO_RULES": Code("tax", "unverifiable", "low", "No tax rules configured for the jurisdiction"),
    "TAX_RATE_INVALID": Code("tax", "discrepancy", "high", "Tax rate not allowed for the jurisdiction"),
    "TAX_ID_MISSING": Code("tax", "discrepancy", "medium", "Tax charged but no vendor tax ID shown"),
    "TAX_ID_INVALID": Code("tax", "discrepancy", "high", "Vendor tax ID has an invalid format"),
    "TAX_CHARGED_ON_EXEMPT": Code("tax", "discrepancy", "high", "Tax charged on exempt or zero-rated items"),
    "TAX_EXEMPTION_UNSUPPORTED": Code("tax", "signal", "medium", "Exemption claimed but no rule supports it"),
    "TAX_REVERSE_CHARGE_CHARGED": Code("tax", "discrepancy", "high", "Vendor charged tax on a reverse-charge supply"),
    "TAX_REVERSE_CHARGE_NOTICE": Code("tax", "signal", "low", "Reverse-charge statement missing from invoice"),
    # Dates
    "DATE_MISSING": Code("dates", "unverifiable", "medium", "No invoice date found"),
    "DATE_UNPARSEABLE": Code("dates", "unverifiable", "medium", "Date could not be read"),
    "DATE_AMBIGUOUS": Code("dates", "signal", "low", "Day and month order is ambiguous"),
    "DATE_FUTURE": Code("dates", "discrepancy", "high", "Invoice date is in the future"),
    "DATE_DUE_BEFORE_ISSUE": Code("dates", "discrepancy", "medium", "Due date is before the invoice date"),
    "DATE_STALE": Code("dates", "signal", "medium", "Invoice is more than a year old"),
    "DATE_BEFORE_PO": Code("dates", "signal", "medium", "Invoice is dated before its PO"),
    # Currency
    "CURRENCY_UNKNOWN": Code("currency", "unverifiable", "medium", "Invoice currency not identified"),
    "FX_RATE_MISSING": Code("currency", "unverifiable", "low", "No FX rate to the base currency"),
    # Anomaly and fraud signals
    "ANOM_ROUND_AMOUNT": Code("anomaly", "signal", "low", "Total is a round amount"),
    "ANOM_BELOW_THRESHOLD": Code("anomaly", "signal", "medium", "Total sits just below an approval threshold"),
    "ANOM_SPLIT": Code("anomaly", "signal", "high", "Possible split invoices to avoid approval"),
    "ANOM_UNUSUAL_AMOUNT": Code("anomaly", "signal", "medium", "Amount unusual for this vendor"),
    "ANOM_WEEKEND": Code("anomaly", "signal", "low", "Invoice dated on a weekend"),
    "ANOM_NEW_VENDOR_LARGE": Code("anomaly", "signal", "medium", "First invoice from vendor is large"),
    # Conflict of interest: the vendor is, or is paid like, one of the organisation's own staff
    "COI_EMPLOYEE_BANK": Code("conflict", "signal", "critical", "Payee bank account belongs to an employee"),
    "COI_EMPLOYEE_TAXID": Code("conflict", "signal", "critical", "Vendor tax ID belongs to an employee"),
    "COI_EMPLOYEE_NAME": Code("conflict", "signal", "high", "Vendor name matches an employee"),
    # Memory (investigator agent): this invoice against the vendor's trusted history
    "MEM_BANK_NEW": Code("memory", "signal", "high", "Bank account not used on this vendor's earlier invoices"),
    "MEM_PRICE_ABOVE_HISTORY": Code("memory", "signal", "medium", "Unit price above this vendor's earlier prices"),
    "MEM_VENDOR_CONFIRMED_ISSUES": Code("memory", "signal", "medium",
                                        "Reviewers confirmed problems with this vendor before"),
    "MEM_BANK_SHARED": Code("memory", "signal", "high", "Bank account also used by another vendor"),
    "MEM_BANK_FLAGGED": Code("memory", "signal", "critical",
                             "Bank account was on an invoice confirmed as a problem"),
    "MEM_PRICE_CREEP": Code("memory", "signal", "medium", "Unit price crept up across earlier invoices"),
    "MEM_DORMANT_VENDOR": Code("memory", "signal", "medium", "Vendor billing again after a long silence"),
}


def finding(code: str, citation: str, **extra) -> dict:
    """Build a finding dict for a catalogue code. ``extra`` may override severity."""
    meta = CODES[code]
    result = {
        "code": code,
        "category": meta.category,
        "kind": meta.kind,
        "severity": meta.severity,
        "check": meta.title,
        "citation": citation,
        "formula": f"{meta.title}: {citation}",
    }
    result.update(extra)
    return result
