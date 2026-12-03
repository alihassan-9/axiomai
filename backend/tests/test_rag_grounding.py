"""Unit tests: RAG policy findings are reported only if their quote is real policy text."""
from app.agents import policy_compliance
from app.agents.policy_compliance import quote_in_context
from app.ai.vector_store import Chunk

POLICY = ["1. Software purchases must not exceed $500.00 per invoice\nwithout prior CFO approval."]


def test_real_quote_accepted_across_line_breaks():
    assert quote_in_context("Software purchases must not exceed $500.00 per invoice without prior",
                            POLICY)


def test_invented_quote_rejected():
    assert not quote_in_context("Software purchases must not exceed $300.00 per invoice", POLICY)


def test_too_short_quote_rejected():
    assert not quote_in_context("software", POLICY)


def test_unverified_rag_finding_is_not_reported(monkeypatch):
    class _Store:
        def __init__(self, org_id):
            pass

        def search(self, query, k=5):
            return [Chunk(doc_id="p", text=POLICY[0])]

    monkeypatch.setattr(policy_compliance, "OrgVectorStore", _Store)
    monkeypatch.setattr(policy_compliance.llm, "generate_json", lambda *a, **k: {"violations": [
        {"message": "Software over cap", "severity": "medium",
         "policy_quote": "Software purchases must not exceed $500.00 per invoice"},
        {"message": "Needs board approval", "severity": "medium",
         "policy_quote": "All purchases require board approval"},   # not in the policy
    ]})
    state = policy_compliance.run({"org_id": "o", "policies": [], "invoice": {"line_items": []}})
    assert [f["message"] for f in state["policy_findings"]] == ["Software over cap"]
    assert [f["message"] for f in state["rag_unverified"]] == ["Needs board approval"]
