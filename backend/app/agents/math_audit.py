"""Math Audit agent: deterministic symbolic verification of every arithmetic
relationship in the extracted invoice.

All checks run on exact Decimal / rational (fractions.Fraction) arithmetic. A discrepancy above one cent
is flagged with the exact delta and a line-level citation. ``savings_amount``
sums only overcharges (vendor billed more than the recomputed value).

Relations checked:
  1. quantity x unit_price = line_total            (each line)
  2. subtotal = sum of line totals
  3. tax = taxable base x tax_rate, where the base is tried as
     (subtotal - discount), (subtotal - discount + shipping + other charges) and
     subtotal, because tax treatment of discounts and freight varies; when the
     organisation's tax rules make some invoiced categories exempt or zero-rated,
     the taxable lines alone are tried as well
  4. grand_total = subtotal - discount + shipping + other charges + tax,
     accepted either gross or net of withholding tax

Every finding carries a stable ``code`` (see ``app.finance.codes``). Missing data
produces ``kind: "unverifiable"`` findings: missing evidence is never a pass.
"""
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from fractions import Fraction

from app.agents.state import AuditState

TOLERANCE = Decimal("0.01")  # up to 1 cent is treated as rounding, not an error
ZERO = Decimal("0")


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _finding(code: str, check: str, expected: Decimal, actual: Decimal, citation: str,
             severity: str = "high") -> dict[str, Any]:
    delta = actual - expected
    return {
        "code": code,
        "category": "math",
        "check": check,
        "kind": "discrepancy",
        "expected": _money(expected),
        "actual": _money(actual),
        "delta": _money(delta),
        "amount_at_risk": abs(_money(delta)),
        "citation": citation,
        "severity": severity,
        "formula": f"{check}: expected {_money(expected)}, document states {_money(actual)}"
                   f" (Δ {_money(delta):+})",
    }


def _unverifiable(code: str, check: str, citation: str, severity: str = "high") -> dict[str, Any]:
    """A check that could not run because the data it needs is missing or unreadable.

    Missing evidence is never treated as a pass: these findings make the audit
    'incomplete' rather than 'verified'."""
    return {
        "code": code,
        "category": "math",
        "check": check,
        "kind": "unverifiable",
        "severity": severity,
        "delta": 0,
        "citation": citation,
        "formula": f"{check}: cannot be verified ({citation})",
    }


def verification_status(findings: list[dict[str, Any]]) -> str:
    """'discrepancies_found' > 'incomplete' > 'verified' (worst state wins).

    Only discrepancies and unverifiable checks count; risk signals do not."""
    kinds = {f.get("kind", "discrepancy") for f in findings}
    if "discrepancy" in kinds:
        return "discrepancies_found"
    if "unverifiable" in kinds:
        return "incomplete"
    return "verified"


def _lines(invoice: dict[str, Any], findings: list[dict[str, Any]]) -> tuple[list[Decimal], bool, Decimal]:
    """Check every line. Returns (line amounts, all lines usable, overcharge)."""
    amounts: list[Decimal] = []
    complete = True
    overcharge = ZERO
    for idx, item in enumerate(invoice.get("line_items", [])):
        qty, price, stated = _dec(item.get("quantity")), _dec(item.get("unit_price")), _dec(item.get("line_total"))
        label = f"Line {idx + 1}: \"{item.get('description', '')[:60]}\""
        check = f"line_item[{idx}] quantity × unit_price"
        if item.get("amount_only") and stated is not None and qty is None and price is None:
            # A single charge per row (no quantity column): nothing to multiply, but the
            # amount still counts toward the subtotal check below.
            amounts.append(stated)
            continue
        if qty is None or price is None:
            missing = [name for name, v in (("quantity", qty), ("unit_price", price)) if v is None]
            findings.append(_unverifiable("DATA_LINE_INCOMPLETE", check, f"{label} is missing {', '.join(missing)}"))
            if stated is not None:
                amounts.append(stated)
            else:
                complete = False
            continue
        if stated is None:
            findings.append(_unverifiable("DATA_LINE_TOTAL_MISSING", f"line_item[{idx}] line_total",
                                          f"{label} has no stated line total", severity="medium"))
        # Exact rational product: no float rounding, then p/q division in Decimal
        # space recovers the exact value.
        product = Fraction(str(qty)) * Fraction(str(price))
        expected = Decimal(product.numerator) / Decimal(product.denominator)
        amounts.append(stated if stated is not None else expected)
        if stated is not None and abs(stated - expected) > TOLERANCE:
            findings.append(_finding(
                "MATH_LINE", check, expected, stated,
                citation=f"{label}: {qty} × {price} = {_money(expected)}, invoice states {_money(stated)}"))
            if stated > expected:
                overcharge += stated - expected
    return amounts, complete, overcharge


def looks_like_invoice(invoice: dict[str, Any]) -> bool:
    """False when nothing an invoice must carry was found: no invoice number, no amounts
    and no line items (a form, a letter, or an unreadable scan)."""
    amounts = ("grand_total", "subtotal", "tax_amount")
    return bool(invoice.get("invoice_number") or invoice.get("line_items")
                or any(invoice.get(k) is not None for k in amounts))


def audit_invoice(invoice: dict[str, Any], exempt: Iterable[str] = ()) -> tuple[list[dict[str, Any]], float]:
    """Return (findings, overcharge_total). ``exempt`` lists lower-case line categories
    that carry no tax (see ``app.finance.controls.exempt_categories``).

    Empty findings == arithmetic verified. Findings with kind 'unverifiable' mean
    a check could not run (missing data); see :func:`verification_status`."""
    findings: list[dict[str, Any]] = []
    if not looks_like_invoice(invoice):
        # Reported first so the plain explanation leads; the specific missing-data codes
        # below are still emitted, since reports and exports key on them.
        findings.append(_unverifiable("DATA_NOT_INVOICE", "document is an invoice",
                                      "no invoice number, amounts or line items were found: this may not be an "
                                      "invoice, or it is a scan whose text could not be read"))
    amounts, lines_complete, overcharge = _lines(invoice, findings)

    # 2. Subtotal == sum of line totals
    stated_subtotal = _dec(invoice.get("subtotal"))
    computed_subtotal = sum(amounts, ZERO) if amounts and lines_complete else None
    if stated_subtotal is not None and computed_subtotal is not None:
        if abs(stated_subtotal - computed_subtotal) > TOLERANCE:
            findings.append(_finding("MATH_SUBTOTAL", "subtotal = Σ line_totals", computed_subtotal,
                                     stated_subtotal, citation=f"Sum of {len(amounts)} line totals"))
            if stated_subtotal > computed_subtotal:
                overcharge += stated_subtotal - computed_subtotal
    base = stated_subtotal if stated_subtotal is not None else computed_subtotal

    discount = abs(_dec(invoice.get("discount_amount")) or ZERO)  # a discount always reduces
    shipping = _dec(invoice.get("shipping_amount")) or ZERO
    other = _dec(invoice.get("other_charges")) or ZERO
    withholding = abs(_dec(invoice.get("withholding_amount")) or ZERO)
    adjustments = -discount + shipping + other

    # 3. Tax: taxable base x tax_rate == tax_amount
    tax_rate, stated_tax = _dec(invoice.get("tax_rate")), _dec(invoice.get("tax_amount"))
    expected_tax = None
    if tax_rate is not None and base is not None:
        candidates = [("subtotal - discount", base - discount)]
        if shipping or other:
            candidates.append(("subtotal - discount + shipping + other charges", base + adjustments))
        if discount:
            candidates.append(("subtotal (before discount)", base))
        nil = {c.lower() for c in exempt}
        items = invoice.get("line_items") or []
        if nil and any(str(i.get("category") or "").lower() in nil for i in items):
            taxable = sum((_dec(i.get("line_total")) or ZERO for i in items
                           if str(i.get("category") or "").lower() not in nil), ZERO)
            candidates.append(("taxable lines only, exempt lines excluded", taxable - discount))
            if shipping or other:
                candidates.append(("taxable lines - discount + shipping + other charges",
                                   taxable - discount + shipping + other))
        computed = [(name, (b * tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
                    for name, b in candidates]
        base_name, expected_tax = computed[0]
        if stated_tax is not None:
            matching = [(n, t) for n, t in computed if abs(stated_tax - t) <= TOLERANCE]
            if matching:
                base_name, expected_tax = matching[0]
            else:
                findings.append(_finding(
                    "MATH_TAX", "tax = taxable base × tax_rate", expected_tax, stated_tax,
                    citation=f"{_money(candidates[0][1])} ({base_name}) × {tax_rate} = {_money(expected_tax)}"
                             + ("; no other taxable base reconciles either" if len(computed) > 1 else "")))
                if stated_tax > expected_tax:
                    overcharge += stated_tax - expected_tax
    elif tax_rate is None and stated_tax is not None and stated_tax != 0:
        findings.append(_unverifiable("DATA_TAX_RATE_MISSING", "tax = taxable base × tax_rate",
                                      f"tax amount {_money(stated_tax)} is charged but no tax rate is stated",
                                      severity="medium"))

    # 4. Grand total == subtotal + adjustments + tax  (gross, or net of withholding)
    stated_total = _dec(invoice.get("grand_total"))
    tax_for_total = stated_tax if stated_tax is not None else (expected_tax or ZERO)
    if stated_total is None:
        findings.append(_unverifiable("DATA_TOTAL_MISSING", "grand_total = subtotal + tax",
                                      "no grand total (amount payable) found in the document"))
    elif base is None:
        findings.append(_unverifiable("DATA_TOTAL_UNVERIFIABLE", "grand_total = subtotal + tax",
                                      "neither a subtotal nor complete line totals are available"))
    else:
        gross = base + adjustments + tax_for_total
        accepted = [gross] + ([gross - withholding] if withholding else [])
        if all(abs(stated_total - t) > TOLERANCE for t in accepted):
            parts = [f"{_money(base)}"]
            if discount:
                parts.append(f"- {_money(discount)} discount")
            if shipping:
                parts.append(f"+ {_money(shipping)} shipping")
            if other:
                parts.append(f"+ {_money(other)} other charges")
            parts.append(f"+ {_money(tax_for_total)} tax")
            if withholding:
                parts.append(f"(or - {_money(withholding)} withholding)")
            findings.append(_finding("MATH_TOTAL", "grand_total = subtotal + adjustments + tax", gross,
                                     stated_total, citation=" ".join(parts) + f" = {_money(gross)}",
                                     severity="critical"))
            if stated_total > gross:
                overcharge += stated_total - gross

    # 5. Structural checks
    if not invoice.get("line_items"):
        findings.append(_unverifiable("DATA_NO_LINES", "line_items present",
                                      "no line items could be extracted from the document"))

    return findings, float(overcharge.quantize(Decimal("0.01")))


def apply_findings(state: AuditState, findings: list[dict[str, Any]], overcharge: float) -> AuditState:
    """Write a math result into state. Shared by this agent and the Correction agent."""
    state["math_findings"] = findings
    state["savings_amount"] = overcharge
    state["math_passed"] = not any(f.get("severity") in ("high", "critical") for f in findings)
    state["verification_status"] = verification_status(findings)
    return state


def exempt_for(state: AuditState) -> list[str]:
    """Exempt and zero-rated categories of this invoice under the organisation's tax rules."""
    from app.finance import controls
    ctx = state.get("context") or controls.empty_context()
    invoice = state.get("invoice", {})
    vendor = controls.match_vendor(invoice.get("vendor", ""), ctx.get("vendors") or [])
    if controls.reverse_charge_rules(invoice, vendor, ctx):
        return []
    return sorted(controls.exempt_categories(invoice, vendor, ctx))


def run(state: AuditState) -> AuditState:
    state["exempt_categories"] = exempt_for(state)
    findings, overcharge = audit_invoice(state.get("invoice", {}), state["exempt_categories"])
    return apply_findings(state, findings, overcharge)
