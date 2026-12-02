"""Shared state passed between agents: this is the Google ADK session state.

ADK keeps it under ``session.state["audit"]``; each workflow agent reads it,
mutates its slice, and writes it back via an event ``state_delta``.
"""
from typing import Any, TypedDict


class AuditState(TypedDict, total=False):
    # Inputs
    audit_id: str
    org_id: str
    doc_id: str
    raw_text: str
    pdf_bytes: bytes
    content_type: str
    policies: list[dict[str, Any]]  # active structured policies (rule_json + ids)

    # Orchestrator
    retries: int

    # Extraction agent
    invoice: dict[str, Any]
    extraction_method: str
    extraction_confidence: float

    # Math audit agent
    math_findings: list[dict[str, Any]]
    savings_amount: float
    math_passed: bool
    verification_status: str  # verified | incomplete | discrepancies_found

    # Policy compliance agent
    policy_findings: list[dict[str, Any]]
    rag_context: list[str]

    # Correction & explainer agent
    corrected: bool  # True when a correction PROPOSAL was produced (never auto-applied)
    proposed_correction: dict[str, Any]  # LLM re-read + its math result, awaiting human review
    review_required: bool
    review_reasons: list[str]

    # Report agent
    narrative: str  # deterministic template: the official, exported report text
    llm_summary: str  # optional LLM prose, kept only if every number in it is verified
    llm_summary_status: str  # accepted | rejected_unverified_numbers | unavailable | pending
    defer_summary: bool  # set by the worker: write llm_summary after the org's audit slot is released

    # Policy RAG
    rag_unverified: list[dict[str, Any]]  # LLM findings whose policy quote is not in the policy text

    # Audit context: master data and history loaded by the worker (see app.finance.controls)
    context: dict[str, Any]

    # Controls agent
    control_findings: list[dict[str, Any]]
    scope: list[dict[str, str]]  # [{"area", "status": performed|partial|not_performed, "detail"}]
    normalized: dict[str, str]  # ISO invoice_date / due_date
    matched_vendor: str
    po_overcharge: float
    exempt_categories: list[str]  # invoice categories the tax rules make exempt or zero-rated

    # Risk & Review agent
    math_status: str  # arithmetic only: verified | incomplete | discrepancies_found
    risk: dict[str, Any]  # score, level, breakdown, materiality, fx_rate, largest_exposure_base

    # Orchestrator record (written on every run)
    trace: list[dict[str, Any]]  # [{"step", "duration_ms"}] in execution order
    orchestration: dict[str, Any]  # {"engine": "google-adk"|"sequential", "fallback_reason", "steps"}

    # Errors
    error: str
