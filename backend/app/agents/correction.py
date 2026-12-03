"""Correction agent: guarded re-extraction proposal when the math audit fails.

When math verification fails AND extraction confidence is low, the mismatch may
be a misread digit rather than a real vendor error. This agent re-runs a focused
LLM extraction telling the model which arithmetic relations failed. A re-read is
kept only if it is at least as grounded in the source text AND removes severe
math findings (the symbolic audit is re-run to check).

Even then it is only a PROPOSAL: the deterministic findings remain the official
audit result, and the audit is flagged for human review. The LLM never
overrides the symbolic math.

Inputs:  math_findings, invoice, raw_text, extraction_confidence (from state)
Output:  state["corrected"] (bool: a proposal was produced), state["proposed_correction"],
         state["review_required"], state["review_reasons"]
"""
import json

from app.agents import math_audit
from app.agents.state import AuditState
from app.ai import llm

CONFIDENCE_THRESHOLD = 0.8

_CORRECTION_SYSTEM = """You are re-checking an invoice extraction that failed arithmetic \
verification. The original OCR/extraction may have misread digits. Re-read the source text \
carefully and return the corrected full invoice JSON in the same schema. Copy values exactly \
from the text. Do not invent numbers that are not present, and never change a value just to \
make the arithmetic agree: vendors do make real billing errors."""


def _try_correction(state: AuditState) -> bool:
    failed = [f["formula"] for f in state.get("math_findings", []) if "formula" in f]
    prompt = (
        f"SOURCE TEXT:\n{state['raw_text'][:12000]}\n\n"
        f"PREVIOUS EXTRACTION:\n{json.dumps(state['invoice'], default=str)}\n\n"
        f"FAILED CHECKS:\n- " + "\n- ".join(failed) +
        "\n\nReturn the corrected invoice JSON only."
    )
    result = llm.generate_json(prompt, system=_CORRECTION_SYSTEM)
    if not result or not isinstance(result.get("line_items"), list):
        return False

    from app.agents.extraction import _grounding_confidence, _sanitize
    corrected = _sanitize(result)
    new_confidence = _grounding_confidence(corrected, state["raw_text"])
    if new_confidence < state.get("extraction_confidence", 0):
        return False  # correction is less grounded than the original: reject
    findings, savings = math_audit.audit_invoice(corrected, state.get("exempt_categories") or ())
    old_findings = state.get("math_findings", [])
    old_severe = sum(1 for f in old_findings if f.get("severity") in ("high", "critical"))
    new_severe = sum(1 for f in findings if f.get("severity") in ("high", "critical"))
    if new_severe < old_severe:
        # A re-read that makes a discrepancy disappear would change the audit
        # conclusion, and a hallucinated "fix" looks exactly like a real one. So the
        # LLM never overrides the symbolic result: the deterministic findings stay the
        # official result and the re-read is stored as a proposal for a human to accept.
        state["proposed_correction"] = {
            "invoice": corrected,
            "math_findings": findings,
            "savings_amount": savings,
            "verification_status": math_audit.verification_status(findings),
            "grounding_confidence": new_confidence,
        }
        state["review_required"] = True
        state.setdefault("review_reasons", []).append(
            f"An LLM re-read of the document suggests {old_severe - new_severe} of {old_severe} severe "
            f"finding(s) may be extraction misreads; confirm against the source document before "
            f"accepting the proposed correction")
        return True
    return False


def run(state: AuditState) -> AuditState:
    needs_correction = (not state.get("math_passed", True)
                        and state.get("extraction_confidence", 1.0) < CONFIDENCE_THRESHOLD
                        and state.get("retries", 0) == 0)
    if needs_correction:
        state["retries"] = state.get("retries", 0) + 1
        state["corrected"] = _try_correction(state)
    return state
