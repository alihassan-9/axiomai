"""End-to-end tests of the agent pipeline: all seven agents, both orchestration engines.

The LLM, Redis progress events and the policy vector store are stubbed so the
tests are deterministic and need no services.
"""
import pytest

from app.agents import correction, extraction, orchestrator, policy_compliance, report

TEXT = """Apex Industrial Parts
Invoice Number: INV-2026-2117
Date: 2026-05-11
Steel brackets (box of 50) Hardware 8 $30.00 $285.00
M8 bolt assortment Hardware 5 $12.40 $62.00
Subtotal: $347.00
Tax (7.00%): $24.29
Grand Total: $371.29
"""

CAP_POLICY = {"id": "p1", "name": "Hardware cap", "rule_json": {"rules": [
    {"field": "line_items[].line_total", "operator": "gt", "value": 250, "severity": "high",
     "message": "Line over $250 hardware cap"}]}}


@pytest.fixture
def offline(monkeypatch, tmp_path):
    events: list[tuple] = []
    monkeypatch.setattr(orchestrator, "publish_progress", lambda *a, **k: events.append(a))
    for module in (extraction, policy_compliance, correction):
        monkeypatch.setattr(module.llm, "generate_json", lambda *a, **k: None)
    monkeypatch.setattr(report.llm, "generate", lambda *a, **k: None)
    monkeypatch.setattr(policy_compliance.OrgVectorStore, "search", lambda self, q, k=5: [])
    monkeypatch.setattr("app.ai.vector_store.settings.vector_store_dir", str(tmp_path))
    return events


def _initial():
    return {"audit_id": "a1", "org_id": "o1", "doc_id": "d1", "raw_text": TEXT,
            "pdf_bytes": b"", "content_type": "text/plain", "policies": [CAP_POLICY], "retries": 0}


def _assert_full_audit(final):
    assert not final.get("error")
    assert [s["step"] for s in final["orchestration"]["steps"]] == [
        "extraction", "math_audit", "controls", "policy_check", "correction", "risk", "report"]
    assert final["savings_amount"] == 45.0
    assert final["verification_status"] == "discrepancies_found"
    assert [f["location"] for f in final["policy_findings"]] == [
        'line item 1: "Steel brackets (box of 50)"']
    assert "Detected overcharge: 45.00 USD" in final["narrative"]


def test_pipeline_runs_on_google_adk(offline):
    pytest.importorskip("google.adk")
    final = orchestrator.run_pipeline(_initial())
    _assert_full_audit(final)
    assert final["orchestration"] == {**final["orchestration"], "engine": "google-adk",
                                      "fallback_reason": ""}
    assert ("a1", "done", "completed", "Audit complete", 100) in offline


def test_sequential_engine_gives_identical_result(offline, monkeypatch):
    pytest.importorskip("google.adk")
    adk = orchestrator.run_pipeline(_initial())
    monkeypatch.setattr(orchestrator, "_run_adk", lambda s: (_ for _ in ()).throw(ImportError("absent")))
    seq = orchestrator.run_pipeline(_initial())
    _assert_full_audit(seq)
    for key in ("invoice", "math_findings", "policy_findings", "savings_amount", "narrative"):
        assert adk[key] == seq[key], key


def test_fallback_is_recorded_not_silent(offline, monkeypatch):
    monkeypatch.setattr(orchestrator, "_run_adk", lambda s: (_ for _ in ()).throw(ImportError("no adk")))
    final = orchestrator.run_pipeline(_initial())
    _assert_full_audit(final)
    assert final["orchestration"]["engine"] == "sequential"
    assert "no adk" in final["orchestration"]["fallback_reason"]


def test_adk_runtime_error_falls_back_and_is_recorded(offline, monkeypatch):
    def broken(_state):
        raise RuntimeError("session store down")
    monkeypatch.setattr(orchestrator, "_run_adk", broken)
    final = orchestrator.run_pipeline(_initial())
    _assert_full_audit(final)
    assert "runtime error: session store down" in final["orchestration"]["fallback_reason"]


def test_stage_failure_marks_audit_failed(offline, monkeypatch):
    monkeypatch.setattr(orchestrator, "_run_adk", lambda s: (_ for _ in ()).throw(ImportError("x")))
    monkeypatch.setattr(orchestrator, "_STEPS", [
        ("extraction", lambda s: (_ for _ in ()).throw(ValueError("parser crashed")), 25)])
    final = orchestrator.run_pipeline(_initial())
    assert final["error"] == "parser crashed"
    assert any(e[1] == "error" for e in offline)
