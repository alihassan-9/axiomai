"""Risk & Review agent: materiality, risk score and the decision to route to a human.

Runs after Correction and before Report. Combines arithmetic, control and policy
findings; marks each finding material or not against the organisation's
materiality (converted to the base currency where an FX rate exists); computes a
transparent risk score; sets the overall verification status; and decides
whether the audit must go to the human review queue, with every reason listed.

Inputs:  math_findings, control_findings, policy_findings, investigation_findings,
         investigation (escalations from the Investigator), context, review_reasons
Output:  risk, verification_status (overall), math_status, review_required,
         review_reasons, scope (arithmetic and policy entries added)
"""
from app.agents import math_audit
from app.agents.state import AuditState
from app.finance import controls, risk


def run(state: AuditState) -> AuditState:
    context = state.get("context") or controls.empty_context()
    settings = controls.settings_of(context)
    math_findings = state.get("math_findings", [])
    control_findings = state.get("control_findings", [])
    policy_findings = state.get("policy_findings", [])
    investigation_findings = state.get("investigation_findings", [])
    escalations = (state.get("investigation") or {}).get("escalations") or []
    for f in policy_findings:
        f.setdefault("kind", "policy")
        f.setdefault("code", "POLICY_RULE" if f.get("source") == "rule-engine" else "POLICY_RAG")

    state["math_status"] = math_audit.verification_status(math_findings)
    status = risk.overall_status(math_findings + control_findings)
    state["verification_status"] = status

    rate = controls.fx_rate(state.get("invoice", {}).get("currency", ""), context)
    assessment = risk.assess(math_findings + control_findings + policy_findings + investigation_findings,
                             materiality=float(settings["materiality_amount"]), rate=rate,
                             review_score=int(settings["review_risk_score"]), verification=status,
                             prior_reasons=state.get("review_reasons", [])
                             + [f"Investigator (vendor history): {e}" for e in escalations])
    state["risk"] = {k: v for k, v in assessment.items() if k not in ("review_required", "review_reasons")}
    state["review_required"] = assessment["review_required"]
    state["review_reasons"] = assessment["review_reasons"]

    arithmetic = {"verified": "performed", "incomplete": "partial", "discrepancies_found": "performed"}
    state["scope"] = [
        {"area": "arithmetic", "status": arithmetic[state["math_status"]],
         "detail": f"{len(state.get('invoice', {}).get('line_items', []))} line item(s); result "
                   f"{state['math_status']}"},
        *state.get("scope", []),
        {"area": "policy", "status": "performed" if state.get("policies") else "not_performed",
         "detail": f"{len(state.get('policies') or [])} active polic(ies)"
                   + ("; RAG policy context searched" if state.get("rag_context") else "")},
    ]
    return state
