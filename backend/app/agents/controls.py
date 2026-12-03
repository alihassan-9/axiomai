"""Controls agent: corroborates the invoice against the organisation's records.

Runs after the Math Audit. Using the audit context prepared by the worker
(vendor master, earlier invoices, purchase orders, goods receipts, tax rules, FX
rates), it checks duplicates, vendor master data, three-way matching, tax rates
and tax IDs, dates, currency and anomaly signals. No LLM is involved.

Inputs:  invoice, context
Output:  control_findings, scope, normalized (ISO dates), po_overcharge;
         savings_amount is increased by any price overcharge against the PO
"""
from app.agents.state import AuditState
from app.finance import controls


def run(state: AuditState) -> AuditState:
    context = state.get("context") or controls.empty_context()
    result = controls.run_all(state.get("invoice", {}), context)
    state["control_findings"] = result["findings"]
    state["scope"] = result["scope"]
    state["normalized"] = result["normalized"]
    state["matched_vendor"] = (result["vendor"] or {}).get("name", "")
    state["po_overcharge"] = result["po_overcharge"]
    if result["po_overcharge"]:
        state["savings_amount"] = round(state.get("savings_amount", 0.0) + result["po_overcharge"], 2)
    return state
