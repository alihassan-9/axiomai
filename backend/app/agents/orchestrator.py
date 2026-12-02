"""Coordinator: decides, step by step, which agent works on the case next.

There is no fixed line from input to output. The case lives on a ``CaseBoard``;
the coordinator looks at it after every step and picks the next agent:

* **Baseline work.** Reading, arithmetic, controls and policy always run (in
  dependency order). They are the minimum evidence of an audit and cannot be
  skipped, whatever any agent says.
* **Requests.** Agents ask each other for help through messages. Arithmetic that
  fails on a low-confidence reading asks the Correction agent for a re-read;
  Controls asks the Investigator to look into a fraud signal or a vendor that
  memory knows; specialists escalate to Risk. A requested agent runs only when
  asked, and only as often as its budget allows.
* **Closing.** Risk decides only when every check is done and no request is open;
  Report always runs last.

Every decision is written to a hash-chained journal with its reason and the
messages it answers, and kept with the audit. Agents run with least privilege
(see ``app.agents.board``): each sees only the facts it declared and may change
only the facts it owns. The coordinator is deterministic: no language model and
no document text can steer which agent runs, so a hostile invoice cannot
redirect the audit. Budgets (steps, runs per agent, messages) stop loops; a case
that hits one fails closed instead of finishing half-checked.
"""
from __future__ import annotations

import copy
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.agents import controls, correction, extraction, investigator, math_audit, policy_compliance, report, risk
from app.agents import memory as agent_memory
from app.agents.board import AccessViolation, CaseBoard, ContractViolation, Message
from app.agents.state import AuditState
from app.finance.risk import ALWAYS_REVIEW
from app.services.events import publish_progress

log = structlog.get_logger(__name__)

ENGINE = "coordinator"
MAX_STEPS = 16

# Control finding categories that make Controls ask the Investigator to follow up.
_INVESTIGATE_CATEGORIES = {"vendor", "conflict", "duplicate", "anomaly"}

Observation = tuple[str, str, str, dict[str, Any]]  # (to, topic, reason, payload)


def _f(*keys: str) -> frozenset[str]:
    return frozenset(keys)


@dataclass(frozen=True)
class AgentSpec:
    name: str
    module: Any  # the stage module; its ``run`` is looked up at call time
    reads: frozenset[str]
    writes: frozenset[str]
    progress: int
    annotates: frozenset[str] = frozenset()  # finding lists it may only add notes to
    mandatory: bool = True
    after: tuple[str, ...] = ()
    inbox: frozenset[str] = frozenset()  # topics it accepts
    outbox: dict[str, frozenset[str]] = field(default_factory=dict)  # topic -> allowed recipients
    max_runs: int = 1
    observe: Callable[[dict[str, Any]], list[Observation]] | None = None

    def run(self, state: AuditState) -> AuditState:
        return self.module.run(state)


# --- what each agent tells the others after it runs -------------------------------
def _after_math(facts: dict[str, Any]) -> list[Observation]:
    if facts.get("math_passed", True) or facts.get("extraction_confidence", 1.0) >= correction.CONFIDENCE_THRESHOLD:
        return []
    failed = [f.get("code", "") for f in facts.get("math_findings") or [] if f.get("severity") in ("high", "critical")]
    return [("correction", "reread",
             f"arithmetic failed ({len(failed)} severe finding(s)) on a reading with "
             f"{facts.get('extraction_confidence', 0):.0%} confidence: the document may have been misread",
             {"failed_codes": failed[:20]})]


def _after_controls(facts: dict[str, Any]) -> list[Observation]:
    signals = sorted({f.get("code", "") for f in facts.get("control_findings") or []
                      if f.get("category") in _INVESTIGATE_CATEGORIES and f.get("kind") != "unverifiable"})
    invoice = facts.get("invoice") or {}
    vendor = facts.get("matched_vendor") or invoice.get("vendor") or ""
    known = bool(vendor) and agent_memory.has_memory(facts.get("context") or {}, vendor,
                                                     invoice.get("bank_account") or "")
    if not signals and not known:
        return []
    reasons = []
    if signals:
        reasons.append(f"fraud or anomaly signal(s): {', '.join(signals[:10])}")
    if known:
        reasons.append("memory holds earlier invoices, reviews or payments related to this vendor")
    return [("investigator", "investigate", "; ".join(reasons), {"signals": signals[:20], "vendor_known": known})]


def _after_correction(facts: dict[str, Any]) -> list[Observation]:
    if not facts.get("corrected"):
        return []
    return [("risk", "escalate", "an AI re-read disagrees with the arithmetic findings; a person must decide", {})]


def _after_investigator(facts: dict[str, Any]) -> list[Observation]:
    escalations = (facts.get("investigation") or {}).get("escalations") or []
    if not escalations:
        return []
    return [("risk", "escalate", f"{len(escalations)} serious finding(s) from the vendor's history",
             {"count": len(escalations)})]


_FINDINGS = _f("math_findings", "control_findings", "policy_findings", "investigation_findings")

AGENTS: list[AgentSpec] = [
    AgentSpec("extraction", extraction,
              reads=_f("raw_text", "pdf_bytes", "content_type"),
              writes=_f("invoice", "extraction_method", "extraction_confidence"), progress=20),
    AgentSpec("math_audit", math_audit,
              reads=_f("invoice", "context", "extraction_confidence"),
              writes=_f("exempt_categories", "math_findings", "math_passed", "savings_amount", "verification_status"),
              progress=35, after=("extraction",), outbox={"reread": _f("correction")}, observe=_after_math),
    AgentSpec("correction", correction,
              reads=_f("math_findings", "math_passed", "extraction_confidence", "raw_text", "invoice",
                       "exempt_categories"),
              writes=_f("retries", "corrected", "proposed_correction", "review_reasons", "review_required"),
              progress=45, mandatory=False, after=("math_audit",), inbox=_f("reread"),
              outbox={"escalate": _f("risk")}, observe=_after_correction),
    AgentSpec("controls", controls,
              reads=_f("invoice", "context"),
              writes=_f("control_findings", "matched_vendor", "normalized", "po_overcharge", "savings_amount", "scope"),
              progress=55, after=("math_audit",), outbox={"investigate": _f("investigator")},
              observe=_after_controls),
    AgentSpec("investigator", investigator,
              reads=_f("invoice", "context", "control_findings", "matched_vendor", "normalized"),
              writes=_f("investigation_findings", "investigation"),
              progress=65, mandatory=False, after=("controls",), inbox=_f("investigate"),
              outbox={"escalate": _f("risk")}, observe=_after_investigator),
    AgentSpec("policy_check", policy_compliance,
              reads=_f("invoice", "org_id", "policies"),
              writes=_f("policy_findings", "rag_context", "rag_unverified"), progress=75, after=("extraction",)),
    # Risk notes materiality on every finding but may not add, drop or edit one.
    AgentSpec("risk", risk,
              reads=_f("context", "invoice", "policies", "rag_context", "investigation"),
              writes=_f("math_status", "review_reasons", "review_required", "risk", "scope", "verification_status"),
              annotates=_FINDINGS, progress=88, inbox=_f("escalate")),
    AgentSpec("report", report,
              reads=_f("invoice", "defer_summary", "extraction_method", "extraction_confidence", "savings_amount",
                       "po_overcharge", "proposed_correction", "review_reasons", "review_required", "risk", "scope",
                       "investigation", "verification_status") | _FINDINGS,
              writes=_f("narrative", "llm_summary", "llm_summary_status"), progress=95, after=("risk",)),
]
_BY_NAME = {a.name: a for a in AGENTS}
_TERMINAL = {"risk", "report"}


def _instrumented(spec: AgentSpec, board: CaseBoard) -> tuple[list[str], float]:
    """Run one agent on its scoped view and commit what it owns."""
    audit_id = board.facts.get("audit_id", "")
    publish_progress(audit_id, spec.name, "running", f"Agent '{spec.name}' started", spec.progress - 10)
    started = time.perf_counter()
    view = board.view_for(spec.name, spec.reads, spec.writes, spec.annotates)
    try:
        result = spec.run(view)
    except AccessViolation as exc:
        if str(exc).startswith("changed '"):
            raise AccessViolation(f"agent '{spec.name}' {exc}") from exc
        raise
    changed = board.commit(spec.name, spec.writes, result if result is not None else view,
                           annotates=spec.annotates, reads=spec.reads)
    duration = round((time.perf_counter() - started) * 1000, 1)
    board.facts.setdefault("trace", []).append({"step": spec.name, "duration_ms": duration})
    publish_progress(audit_id, spec.name, "completed", f"Agent '{spec.name}' finished", spec.progress)
    return changed, duration


def _observe(spec: AgentSpec, board: CaseBoard, step: int) -> None:
    if spec.observe is None:
        return
    facts = {k: board.facts[k] for k in spec.reads | spec.writes | spec.annotates if k in board.facts}
    for to, topic, reason, payload in spec.observe(facts):
        if board.post(spec.name, spec.outbox, to, topic, reason, payload, step) is None:
            log.warning("agent_message_rejected", agent=spec.name, to=to, topic=topic)


def _next(board: CaseBoard) -> tuple[AgentSpec, str] | None:
    """The coordinator's decision: the next agent and why, or None when the case is closed."""
    done = lambda name: board.runs.get(name, 0) > 0  # noqa: E731
    for spec in AGENTS:
        if board.runs.get(spec.name, 0) >= spec.max_runs or not all(done(d) for d in spec.after):
            continue
        pending = board.pending_for(spec.name)
        if spec.name == "risk":
            baseline = all(done(a.name) for a in AGENTS if a.mandatory and a.name not in _TERMINAL)
            open_requests = [m for a in AGENTS if a.name not in _TERMINAL for m in board.pending_for(a.name)]
            if baseline and not open_requests:
                why = "every check has run and no request is open: score the risk and decide on review"
                if pending:
                    why += f" ({len(pending)} escalation(s) from other agents)"
                return spec, why
            continue
        if spec.name == "report":
            return spec, "risk is decided: write the official report"
        if spec.mandatory and not done(spec.name):
            return spec, "baseline check that every audit must run"
        if pending:
            return spec, "; ".join(f"request #{m.id} from {m.sender}: {m.reason}" for m in pending)
    return None


def _drop_unanswerable(board: CaseBoard, step: int) -> None:
    """Requests to an agent that has used its budget can no longer be answered."""
    for spec in AGENTS:
        if board.runs.get(spec.name, 0) >= spec.max_runs:
            stale = board.pending_for(spec.name)
            if stale:
                board.settle(stale, "dropped", step, f"{spec.name} already used its {spec.max_runs} run(s)")


def _coordinate(board: CaseBoard) -> None:
    step = len(board.journal)
    while True:
        _drop_unanswerable(board, step)
        choice = _next(board)
        if choice is None:
            break
        step += 1
        if step > MAX_STEPS:
            raise RuntimeError(f"coordinator stopped after {MAX_STEPS} steps without closing the case")
        spec, reason = choice
        handles = board.pending_for(spec.name)
        board.decide(spec.name, reason, handles)
        _instrumented(spec, board)
        board.settle(handles, "handled", step)
        _observe(spec, board, step)

    leftover = [m for m in board.messages if m.status == "pending"]
    board.settle(leftover, "dropped", step, "case closed before an agent could take it up")
    missing = [a.name for a in AGENTS if a.mandatory and not board.runs.get(a.name)]
    if missing:
        raise RuntimeError(f"case closed without baseline agent(s): {', '.join(missing)}")
    if board.journal and board.journal[-1]["agent"] != "report":
        raise RuntimeError("case closed without the report being written last")
    verify_case(board.facts)


_SEVERE = ("high", "critical")


def verify_case(facts: dict[str, Any]) -> None:
    """Independent check before a case may close. Whatever any agent did, the result
    must be internally consistent: serious findings force a review, a failed
    calculation cannot be reported as verified, and the report states every finding."""
    findings = [f for key in ("math_findings", "control_findings", "investigation_findings", "policy_findings")
                for f in facts.get(key) or []]
    needs_review = [f.get("code") for f in findings
                    if f.get("severity") == "critical" or f.get("code") in ALWAYS_REVIEW]
    if (facts.get("investigation") or {}).get("escalations"):
        needs_review.append("investigator escalation")
    if facts.get("proposed_correction"):
        needs_review.append("correction proposal")
    if needs_review and not facts.get("review_required"):
        raise ContractViolation(f"case would close without human review despite {needs_review[0]}")
    severe_math = [f for f in facts.get("math_findings") or []
                   if f.get("kind", "discrepancy") == "discrepancy" and f.get("severity") in _SEVERE]
    if severe_math and "verified" in (facts.get("verification_status"), facts.get("math_status")):
        raise ContractViolation("case would be reported as verified despite a failed calculation")
    narrative = facts.get("narrative") or ""
    if facts.get("review_required") and "HUMAN REVIEW REQUIRED" not in narrative:
        raise ContractViolation("the report hides that human review is required")
    titled = set(report._CATEGORY_TITLES)
    expected = ([f.get("citation", "") for f in severe_math]
                + [f"{f.get('code')}: {f.get('citation', '')}" for f in facts.get("control_findings") or []
                   if f.get("category") in titled]
                + [f.get("citation", "") for f in facts.get("investigation_findings") or []]
                + [f.get("message", "") for f in facts.get("policy_findings") or []])
    missing = [text for text in expected if text and text not in narrative]
    if missing:
        raise ContractViolation(f"the report leaves out a finding: {missing[0][:120]}")


def _board_for(state: AuditState) -> CaseBoard:
    board = CaseBoard(facts=state)  # type: ignore[arg-type]
    record = state.get("orchestration") or {}
    board.journal.extend(copy.deepcopy(record.get("decisions") or []))
    board.messages.extend(Message(**m) for m in copy.deepcopy(record.get("messages") or []))
    for entry in state.get("trace") or []:
        board.runs[entry["step"]] = board.runs.get(entry["step"], 0) + 1
    return board


def run_stage(name: str, state: AuditState) -> AuditState:
    """Run one agent ahead of the case (the worker reads documents before its turn).
    It is recorded in the journal; ``run_pipeline`` then counts it as done."""
    spec = _BY_NAME[name]
    board = _board_for(state)
    board.decide(spec.name, "run ahead of the case by the worker (reading needs no other invoices)", [])
    _instrumented(spec, board)
    _observe(spec, board, len(board.journal))
    board.facts["orchestration"] = {"engine": ENGINE, "fallback_reason": "", **board.record(),
                                    "steps": board.facts.get("trace", [])}
    return board.facts  # type: ignore[return-value]


def warm_up() -> None:
    """Kept for callers that warm up at process start; the coordinator has nothing slow to load."""
    return None


def warm_up_in_background() -> None:
    return None


def run_pipeline(initial: AuditState) -> AuditState:
    """Run the case to the end under the coordinator. Returns the final state, or the
    initial state with ``error`` set when an agent fails or a budget is exceeded."""
    publish_progress(initial["audit_id"], "orchestrator", "running", "Coordinator started", 5)
    try:
        # A shallow copy is enough: agents get frozen views or private copies, never
        # the caller's objects, so the input is never changed.
        board = _board_for(dict(initial))
        _coordinate(board)
        final = board.facts
        final["orchestration"] = {"engine": ENGINE, "fallback_reason": "", **board.record(),
                                  "steps": final.get("trace", [])}
        publish_progress(initial["audit_id"], "done", "completed", "Audit complete", 100)
        return final  # type: ignore[return-value]
    except AccessViolation as exc:
        log.error("agent_access_violation", audit_id=initial.get("audit_id"), error=str(exc))
        publish_progress(initial["audit_id"], "error", "failed", str(exc), 100)
        initial["error"] = f"security: {exc}"
        return initial
    except ContractViolation as exc:
        log.error("case_integrity_violation", audit_id=initial.get("audit_id"), error=str(exc))
        publish_progress(initial["audit_id"], "error", "failed", str(exc), 100)
        initial["error"] = f"integrity: {exc}"
        return initial
    except Exception as exc:
        log.exception("pipeline_failed", audit_id=initial.get("audit_id"))
        publish_progress(initial["audit_id"], "error", "failed", str(exc), 100)
        initial["error"] = str(exc)
        return initial
