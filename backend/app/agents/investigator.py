"""Investigator agent: follows up what one invoice alone cannot show, using memory.

It does not run on every invoice. The Controls agent asks for it (a fraud signal,
or a vendor or bank account that memory knows), and the coordinator schedules it.
It then compares the invoice with the organisation's history:

  MEM_BANK_FLAGGED             the bank account was on an invoice reviewers confirmed as a
                               serious problem (any vendor)
  MEM_BANK_SHARED              another vendor was paid into the same bank account
  MEM_BANK_NEW                 payment to an account this vendor never used before
                               (only when the vendor master did not already flag it)
  MEM_PRICE_ABOVE_HISTORY      a unit price more than 10% above every earlier price for the
                               same item and currency (needs 2+ earlier prices)
  MEM_PRICE_CREEP              small step-by-step rises that each stay under 10% but add up
                               to 15% or more over 3+ earlier prices
  MEM_DORMANT_VENDOR           first invoice after a year or more of silence
  MEM_VENDOR_CONFIRMED_ISSUES  reviewers confirmed serious problems on this vendor before

Reviewers who repeatedly overruled the same kind of finding for this vendor are
reported as a note for the next reviewer. Memory never removes or softens a
finding: a person decides.

Inputs:  invoice, context, control_findings, matched_vendor, normalized
Output:  investigation_findings, investigation
"""
from __future__ import annotations

from app.agents import memory
from app.agents.state import AuditState
from app.finance.codes import finding
from app.finance.controls import mask
from app.finance.text import normalize_name, normalize_reference

PRICE_TOLERANCE = 0.10  # above the highest earlier price by more than this is flagged
MIN_PRICE_HISTORY = 2
CREEP_MIN_HISTORY = 3
CREEP_TOTAL = 0.15  # cumulative rise over the earliest trusted price
DORMANT_DAYS = 365
NOTE_AFTER_OVERRIDES = 2


def _bank_checks(invoice: dict, vendor: str, profile: dict, context: dict, control_codes: set,
                 findings: list, checked: list) -> None:
    bank = normalize_reference(invoice.get("bank_account") or "")
    if not bank:
        return
    usage = memory.bank_usage(context, bank, vendor)
    checked.append("bank account against all earlier invoices and reviews")
    if usage["flagged_reviews"]:
        findings.append(finding(
            "MEM_BANK_FLAGGED",
            f"payment requested to {mask(bank)}, the account on {usage['flagged_reviews']} earlier invoice(s) "
            f"reviewers confirmed as a serious problem. Do not pay before checking"))
    if usage["other_vendors"]:
        names = ", ".join(usage["other_vendors"][:3])
        findings.append(finding(
            "MEM_BANK_SHARED",
            f"payment requested to {mask(bank)}, which {len(usage['other_vendors'])} other vendor(s) "
            f"({names}) were also paid into. Separate suppliers rarely share an account"))
    if profile["bank_accounts"] and bank not in profile["bank_accounts"] and "VENDOR_BANK_CHANGED" not in control_codes:
        known = ", ".join(sorted(mask(b) for b in profile["bank_accounts"]))
        findings.append(finding(
            "MEM_BANK_NEW",
            f"payment requested to {mask(bank)}; this vendor's {profile['trusted_invoices']} earlier trusted "
            f"invoice(s) used {known}. Confirm the change with the vendor through a known contact before paying"))


def _price_checks(invoice: dict, profile: dict, findings: list, checked: list) -> None:
    currency = (invoice.get("currency") or "").upper()
    if profile["unit_prices"]:
        checked.append("unit prices against earlier trusted invoices")
    for i, item in enumerate(invoice.get("line_items") or [], start=1):
        price = memory._num(item.get("unit_price"))
        desc = item.get("description") or ""
        past = profile["unit_prices"].get((normalize_name(desc), currency), [])
        if not price or len(past) < MIN_PRICE_HISTORY:
            continue
        prices = [p for _, p in past]
        ceiling = max(prices)
        quantity = memory._num(item.get("quantity")) or 1.0
        if price > ceiling * (1 + PRICE_TOLERANCE) + 0.005:
            findings.append(finding(
                "MEM_PRICE_ABOVE_HISTORY",
                f'line {i} "{desc}": unit price {price:,.2f} {currency} is {price / ceiling - 1:.0%} above the '
                f"highest of {len(past)} earlier price(s) from this vendor ({ceiling:,.2f})",
                amount_at_risk=round((price - ceiling) * quantity, 2)))
            continue
        dated = sorted((d, p) for d, p in past if d is not None)
        series = [p for _, p in dated]
        if len(series) >= CREEP_MIN_HISTORY and all(b >= a for a, b in zip(series, series[1:])) \
                and price >= series[-1] and price >= series[0] * (1 + CREEP_TOTAL) - 0.005:
            steps = " → ".join(f"{p:,.2f}" for p in series + [price])
            findings.append(finding(
                "MEM_PRICE_CREEP",
                f'line {i} "{desc}": price rose step by step over {len(series) + 1} invoices ({steps} {currency}), '
                f"{price / series[0] - 1:.0%} in total, each step small enough to pass unnoticed",
                amount_at_risk=round((price - series[0]) * quantity, 2)))


def run(state: AuditState) -> AuditState:
    invoice = state.get("invoice") or {}
    context = state.get("context") or {}
    vendor = state.get("matched_vendor") or invoice.get("vendor") or ""
    profile = memory.vendor_profile(context, vendor)
    control_codes = {f.get("code") for f in state.get("control_findings") or []}
    findings: list[dict] = []
    checked: list[str] = []
    notes: list[str] = []

    _bank_checks(invoice, vendor, profile, context, control_codes, findings, checked)
    _price_checks(invoice, profile, findings, checked)

    issued = memory._date((state.get("normalized") or {}).get("invoice_date"))
    last = profile["last_invoice_date"]
    if issued and last and (issued - last).days >= DORMANT_DAYS:
        checked.append("time since the vendor's last invoice")
        findings.append(finding(
            "MEM_DORMANT_VENDOR",
            f"first invoice from this vendor in {(issued - last).days} days (last one {last.isoformat()}). "
            f"Dormant vendor records are a common route for fake invoices: confirm the vendor is still active"))

    if profile["confirmed_reviews"]:
        checked.append("earlier reviewer decisions")
        findings.append(finding(
            "MEM_VENDOR_CONFIRMED_ISSUES",
            f"reviewers confirmed serious findings on {profile['confirmed_reviews']} earlier invoice(s) "
            f"from this vendor"))
    for code, count in sorted(profile["overridden_codes"].items()):
        if count >= NOTE_AFTER_OVERRIDES and code in control_codes:
            notes.append(f"Reviewers overruled {code} for this vendor {count} times before; "
                         f"check whether it applies here")

    escalations = [f"{f['check']}: {f['citation']}" for f in findings if f["severity"] in ("high", "critical")]
    state["investigation_findings"] = findings
    state["investigation"] = {
        "vendor": vendor, "earlier_invoices": profile["invoices"], "trusted_invoices": profile["trusted_invoices"],
        "checked": checked, "notes": notes, "escalations": escalations,
    }
    return state
