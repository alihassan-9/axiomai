"""Materiality, risk scoring and review routing.

Materiality: a finding's monetary impact (``amount_at_risk``, in invoice currency)
is converted to the base currency and compared with the organisation's
materiality amount. Without an FX rate the invoice-currency amount is used and
the conversion gap is reported (FX_RATE_MISSING).

Risk score (0-100) is additive and transparent: each finding contributes by
severity, signals at half weight, and material findings add a fixed amount. The
breakdown is stored so a reviewer can see exactly why an audit scored as it did.
"""
from typing import Any

SEVERITY_POINTS = {"critical": 40, "high": 20, "medium": 8, "low": 3, "info": 0}
MATERIAL_POINTS = 10
# Possible duplicate payments, blocked vendors, changed bank details and split invoices
# are classic loss and fraud routes: a person always looks, whatever the score.
# A vendor that is really an employee (shared bank account, tax ID or name) is the
# classic fake-vendor and kickback route, so those always go to a person too.
ALWAYS_REVIEW = {"DUP_FILE", "DUP_EXACT", "DUP_NEAR", "VENDOR_BLOCKED", "VENDOR_BANK_CHANGED", "ANOM_SPLIT",
                 "COI_EMPLOYEE_BANK", "COI_EMPLOYEE_TAXID", "COI_EMPLOYEE_NAME",
                 "MEM_BANK_NEW", "MEM_BANK_SHARED", "MEM_BANK_FLAGGED"}


def counts_toward_status(f: dict[str, Any]) -> bool:
    """Low-severity unverifiable items are scope limitations (e.g. no vendor master
    configured), reported in the scope section rather than making the audit incomplete."""
    return not (f.get("kind") == "unverifiable" and f.get("severity") == "low")


def overall_status(findings: list[dict[str, Any]]) -> str:
    kinds = {f.get("kind", "discrepancy") for f in findings if counts_toward_status(f)}
    if "discrepancy" in kinds:
        return "discrepancies_found"
    if "unverifiable" in kinds:
        return "incomplete"
    return "verified"


def assess(findings: list[dict[str, Any]], materiality: float, rate: float | None,
           review_score: int, verification: str, prior_reasons: list[str]) -> dict[str, Any]:
    """Annotate findings with materiality and return the risk assessment."""
    score = 0
    breakdown: list[dict[str, Any]] = []
    amount_at_risk = 0.0
    for f in findings:
        amount = abs(float(f.get("amount_at_risk") or 0.0))
        in_base = amount * rate if rate is not None else amount
        f["amount_at_risk_base"] = round(in_base, 2)
        f["material"] = bool(amount and in_base >= materiality)
        points = SEVERITY_POINTS.get(f.get("severity", "medium"), 8)
        if f.get("kind") == "signal":
            points //= 2
        if not counts_toward_status(f):
            points = 0
        if f["material"]:
            points += MATERIAL_POINTS
        if points:
            score += points
            breakdown.append({"code": f.get("code", f.get("check", "")), "points": points})
        if f.get("kind") == "discrepancy":
            amount_at_risk = max(amount_at_risk, in_base)  # largest single exposure, not a sum
    score = min(score, 100)
    level = "high" if score >= 60 else "medium" if score >= 25 else "low"

    reasons = list(prior_reasons)
    for f in findings:
        if f.get("code") in ALWAYS_REVIEW:
            reasons.append(f"{f.get('code')}: {f.get('citation', '')}")
        elif f.get("severity") == "critical":
            reasons.append(f"critical finding {f.get('code', f.get('check'))}: {f.get('citation', '')}")
        elif f.get("material") and f.get("kind") == "discrepancy":
            reasons.append(f"material discrepancy {f.get('code', f.get('check'))} "
                           f"({f['amount_at_risk_base']:,.2f} at or above materiality {materiality:,.2f})")
    if verification == "incomplete":
        reasons.append("the audit is incomplete: some checks could not run on the data available")
    if score >= review_score:
        reasons.append(f"risk score {score} is at or above the review threshold {review_score}")
    reasons = list(dict.fromkeys(reasons))  # de-duplicate, keep order
    return {"score": score, "level": level, "breakdown": breakdown,
            "materiality": materiality, "fx_rate": rate,
            "largest_exposure_base": round(amount_at_risk, 2),
            "review_required": bool(reasons), "review_reasons": reasons}
