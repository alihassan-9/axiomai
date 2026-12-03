"""Journal entry validation.

Checks: at least two lines; each line strictly one-sided and positive; debits
equal credits exactly (Decimal); every account exists in the chart and is active.
When the entry posts an audited invoice, it must also follow the accounts
payable pattern: credit a liability for the invoice total, debit expense or asset
accounts, and post any tax to a tax account.
"""
from decimal import Decimal, InvalidOperation
from typing import Any

ACCOUNT_TYPES = {"asset", "liability", "equity", "revenue", "expense"}
TOLERANCE = Decimal("0.005")


def _amount(value: Any) -> Decimal | None:
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _f(code: str, severity: str, message: str, **extra) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, **extra}


def validate_entry(lines: list[dict[str, Any]], accounts: list[dict[str, Any]],
                   invoice: dict[str, Any] | None = None) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    chart = {str(a["code"]): a for a in accounts}
    debit_total = credit_total = Decimal("0")
    if len(lines) < 2:
        findings.append(_f("JE_TOO_FEW_LINES", "high", "a journal entry needs at least two lines"))
    for i, line in enumerate(lines, start=1):
        debit, credit = _amount(line.get("debit")), _amount(line.get("credit"))
        code = str(line.get("account", "")).strip()
        if debit is None or credit is None:
            findings.append(_f("JE_BAD_AMOUNT", "high", f"line {i}: amount is not a number", line=i))
            continue
        if debit < 0 or credit < 0:
            findings.append(_f("JE_NEGATIVE", "high", f"line {i}: negative amount; use the other side", line=i))
        if (debit > 0) == (credit > 0):
            findings.append(_f("JE_ONE_SIDED", "high",
                               f"line {i}: must have exactly one of debit or credit", line=i))
        debit_total += debit
        credit_total += credit
        account = chart.get(code)
        if account is None:
            findings.append(_f("JE_UNKNOWN_ACCOUNT", "high", f"line {i}: account {code or '(blank)'} is not in the "
                               f"chart of accounts", line=i))
        elif not account.get("is_active", True):
            findings.append(_f("JE_INACTIVE_ACCOUNT", "medium", f"line {i}: account {code} is inactive", line=i))
    if abs(debit_total - credit_total) > TOLERANCE:
        findings.append(_f("JE_UNBALANCED", "critical", f"debits {debit_total:.2f} do not equal credits "
                           f"{credit_total:.2f} (difference {debit_total - credit_total:+.2f})"))

    if invoice is not None:
        findings += _check_invoice_posting(lines, chart, invoice)
    return {"valid": not any(f["severity"] in ("high", "critical") for f in findings),
            "debit_total": float(debit_total), "credit_total": float(credit_total), "findings": findings}


def _check_invoice_posting(lines: list[dict], chart: dict[str, dict], invoice: dict) -> list[dict]:
    findings = []
    total = _amount(invoice.get("grand_total"))
    tax = _amount(invoice.get("tax_amount")) or Decimal("0")

    def side(kind: str, types: set[str]) -> Decimal:
        result = Decimal("0")
        for line in lines:
            account = chart.get(str(line.get("account", "")).strip())
            if account and account.get("type") in types:
                result += _amount(line.get(kind)) or Decimal("0")
        return result

    payable = side("credit", {"liability"})
    if total is not None and total and abs(payable - total) > TOLERANCE:
        findings.append(_f("JE_PAYABLE_MISMATCH", "high", f"liability credited {payable:.2f}, invoice total is "
                           f"{total:.2f}"))
    expense = side("debit", {"expense", "asset"})
    if expense == 0:
        findings.append(_f("JE_NO_EXPENSE", "high", "no expense or asset account is debited"))
    if tax:
        tax_lines = [line for line in lines
                     if "tax" in str(chart.get(str(line.get("account", "")).strip(), {}).get("name", "")).lower()
                     or "vat" in str(chart.get(str(line.get("account", "")).strip(), {}).get("name", "")).lower()
                     or "gst" in str(chart.get(str(line.get("account", "")).strip(), {}).get("name", "")).lower()]
        posted = sum((_amount(line.get("debit")) or Decimal("0") for line in tax_lines), Decimal("0"))
        if abs(posted - tax) > TOLERANCE:
            findings.append(_f("JE_TAX_MISMATCH", "medium", f"tax accounts debited {posted:.2f}, invoice tax is "
                               f"{tax:.2f}"))
    if any(chart.get(str(line.get("account", "")).strip(), {}).get("type") == "revenue" for line in lines):
        findings.append(_f("JE_REVENUE_ON_PURCHASE", "medium", "a purchase invoice is posted to a revenue account"))
    return findings
