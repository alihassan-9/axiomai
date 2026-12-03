"""Report agent: the human-readable, explainable audit narrative.

The official report text (``state["narrative"]``, the one exported to PDF) is a
deterministic template rendered from the verified findings: summary, every
discrepancy with its exact citation, checks that could not run, policy
violations, any correction proposal and the review status. Nothing in it comes
from the LLM, so every number and every warning is exactly as verified.

When the LLM is available it may also write a short prose summary. That summary
is kept (``state["llm_summary"]``) only if every number in it appears in the
template, and it is always labelled as AI-written. It never replaces the
official text.

Inputs:  math_findings, control_findings, investigation_findings, policy_findings, invoice,
         savings_amount, review fields
Output:  state["narrative"], state["llm_summary"], state["llm_summary_status"]
"""
from app.agents.extraction import _number_tokens
from app.agents.state import AuditState
from app.ai import llm


def _money(amount: float, currency: str) -> str:
    return f"{amount:,.2f} {currency}".strip()


def _template_narrative(state: AuditState) -> str:
    invoice = state.get("invoice", {})
    currency = invoice.get("currency") or ""
    math_findings = state.get("math_findings", [])
    policy_findings = state.get("policy_findings", [])
    lines = [
        f"Audit report for invoice {invoice.get('invoice_number') or '(no number)'} "
        f"from {invoice.get('vendor') or 'unknown vendor'}"
        f"{f' (currency {currency})' if currency else ' (currency not identified)'}.",
        f"Extracted {len(invoice.get('line_items', []))} line item(s) "
        f"(method: {state.get('extraction_method', 'n/a')}, "
        f"confidence: {state.get('extraction_confidence', 0):.0%}).",
    ]
    discrepancies = [f for f in math_findings if f.get("kind", "discrepancy") == "discrepancy"
                     and f.get("severity") in ("high", "critical")]
    unverifiable = [f for f in math_findings if f.get("kind") == "unverifiable"]
    if discrepancies:
        lines.append(f"Mathematical verification FAILED: {len(discrepancies)} discrepancies:")
        lines.extend(f"  • {f['citation']} (Δ {f.get('delta', 0):+.2f})" for f in discrepancies)
        if state.get("savings_amount", 0) > 0:
            lines.append(f"Detected overcharge: {_money(state['savings_amount'], currency)}.")
    if unverifiable:
        lines.append(f"Arithmetic could NOT be fully verified: {len(unverifiable)} check(s) "
                     f"lacked the data they need:")
        lines.extend(f"  • {f['check']}: {f['citation']}" for f in unverifiable)
    if not discrepancies and not unverifiable:
        lines.append("All arithmetic verified correct via symbolic recomputation.")
    _controls_section(state, lines, currency)
    _investigation_section(state, lines)
    if policy_findings:
        lines.append(f"Policy compliance: {len(policy_findings)} violation(s):")
        lines.extend(f"  • [{f.get('severity', 'medium').upper()}] {f.get('message', '')} ({f.get('location', '')})"
                     for f in policy_findings)
    else:
        lines.append("No policy violations detected.")
    proposal = state.get("proposed_correction")
    if proposal:
        lines.append("Correction PROPOSED (not applied): an LLM re-read of the document gives "
                     "different values. The findings above remain the official result until a "
                     "reviewer accepts the proposal. Under the proposal:")
        remaining = [f for f in proposal.get("math_findings", [])
                     if f.get("severity") in ("high", "critical")]
        lines.append(f"  • {len(remaining)} severe finding(s) would remain; overcharge would be "
                     f"{_money(proposal.get('savings_amount', 0.0), currency)}")
    _risk_and_scope_section(state, lines)
    if state.get("review_required"):
        lines.append("HUMAN REVIEW REQUIRED: " + "; ".join(state.get("review_reasons", [])))
    else:
        lines.append("No human review required by the configured rules.")
    lines.append("Limitations: this is an automated audit of one document against the records "
                 "configured in Axiom. It gathers and tests evidence for a qualified reviewer; it is not "
                 "an audit opinion.")
    return "\n".join(lines)


def _investigation_section(state: AuditState, lines: list[str]) -> None:
    """What the Investigator found in the vendor's history, when it was asked to look."""
    investigation = state.get("investigation")
    if not investigation:
        return
    findings = state.get("investigation_findings", [])
    lines.append(f"Vendor history ({investigation.get('trusted_invoices', 0)} earlier trusted invoice(s) "
                 f"compared): {len(findings)} finding(s).")
    lines.extend(f"  • [{f.get('severity', 'medium').upper()}] {f['check']}: {f['citation']}" for f in findings)
    lines.extend(f"  • Note for the reviewer: {n}" for n in investigation.get("notes", []))


_CATEGORY_TITLES = {
    "duplicate": "Duplicate checks", "vendor": "Vendor master data", "matching": "Three-way match",
    "tax": "Tax rules and tax ID", "dates": "Dates", "currency": "Currency", "anomaly": "Risk signals",
    "conflict": "Conflict of interest",
}


def _controls_section(state: AuditState, lines: list[str], currency: str) -> None:
    findings = state.get("control_findings", [])
    if not findings:
        if state.get("scope"):
            lines.append("Controls: no exceptions found in the checks performed (see scope).")
        return
    for category, title in _CATEGORY_TITLES.items():
        items = [f for f in findings if f.get("category") == category]
        if not items:
            continue
        lines.append(f"{title}:")
        for f in items:
            label = {"signal": "SIGNAL", "unverifiable": "NOT CHECKED"}.get(f.get("kind", ""), "EXCEPTION")
            material = " [MATERIAL]" if f.get("material") else ""
            lines.append(f"  • [{f.get('severity', 'medium').upper()} {label}]{material} {f.get('code')}: "
                         f"{f.get('citation', '')}")
    if state.get("po_overcharge"):
        lines.append(f"Price overcharge against the purchase order: {_money(state['po_overcharge'], currency)}.")


_STATUS_TEXT = {"verified": "VERIFIED", "incomplete": "INCOMPLETE (some checks could not run)",
                "discrepancies_found": "EXCEPTIONS FOUND"}


def _risk_and_scope_section(state: AuditState, lines: list[str]) -> None:
    risk = state.get("risk")
    if risk:
        lines.append(f"Overall result: {_STATUS_TEXT.get(state.get('verification_status', ''), 'n/a')}. "
                     f"Risk score {risk['score']}/100 ({risk['level']}); materiality "
                     f"{risk['materiality']:,.2f} in base currency.")
    scope = state.get("scope", [])
    if scope:
        lines.append("Scope:")
        status_text = {"performed": "performed", "partial": "partly performed", "not_performed": "NOT performed"}
        lines.extend(f"  • {s['area'].replace('_', ' ')}: {status_text.get(s['status'], s['status'])} "
                     f"({s['detail']})" for s in scope)


def _numbers_verified(summary: str, template: str) -> bool:
    """True when every number in the LLM summary also appears in the verified template."""
    return _number_tokens(summary) <= _number_tokens(template)


def summarise(template: str) -> tuple[str, str]:
    """Optional LLM prose for a finished report: (summary, status). Kept only when
    every number in it appears in the verified template."""
    summary = llm.generate(
        "Summarise this audit report in 2-3 clear professional paragraphs for a finance manager. "
        "Keep every number exactly as stated. Do not add information, and keep every warning "
        "about unverified checks or required review.\n\n" + template,
        system="You are a senior financial auditor writing an audit summary.",
    )
    if not summary or not summary.strip():
        return "", "unavailable"
    if _numbers_verified(summary, template):
        return summary.strip(), "accepted"
    return "", "rejected_unverified_numbers"


def run(state: AuditState) -> AuditState:
    template = _template_narrative(state)
    state["narrative"] = template
    if state.get("defer_summary"):
        # The worker writes the summary after the organisation's audit slot is released:
        # it depends on nothing but this report, so other invoices need not wait for it.
        state["llm_summary"], state["llm_summary_status"] = "", "pending"
        return state
    state["llm_summary"], state["llm_summary_status"] = summarise(template)
    return state
