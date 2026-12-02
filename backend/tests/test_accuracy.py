"""Accuracy measured from reviewer decisions and reported misses."""
from sqlalchemy.orm import Session

from app.models import Audit
from tests.test_integration import INVOICE_TEXT, _client, _close_clients, env, headers, run_audit  # noqa: F401


def test_flag_precision_and_missed_rate_from_what_people_did(env):
    client = _client()
    reviewer = headers("reviewer", "analyst")
    flagged = [run_audit(env, "doc-a"), run_audit(env, "doc-b", text=INVOICE_TEXT.replace("2117", "2118"))]
    queue = {r["audit_id"]: r["id"] for r in client.get("/api/v1/reviews", headers=reviewer).json()}
    assert set(flagged) <= set(queue)
    assert client.post(f"/api/v1/reviews/{queue[flagged[0]]}/decide", headers=reviewer,
                       json={"decision": "confirm", "notes": "Real problem"}).status_code == 200
    assert client.post(f"/api/v1/reviews/{queue[flagged[1]]}/decide", headers=reviewer,
                       json={"decision": "override", "notes": "Delivery was confirmed by phone"}).status_code == 200

    passed = run_audit(env, "doc-c", text=INVOICE_TEXT.replace("2117", "2119"))
    with Session(env) as db:  # make it an audit Axiom passed
        audit = db.get(Audit, passed)
        audit.findings_json = {**audit.findings_json, "review_required": False, "verification_status": "verified"}
        db.commit()
    analyst = headers("analyst", "analyst")
    short = client.post(f"/api/v1/accuracy/audits/{passed}/feedback", headers=analyst,
                        json={"kind": "missed_problem", "notes": "short"})
    assert short.status_code == 422  # a reason is required
    assert client.post(f"/api/v1/accuracy/audits/{passed}/feedback", headers=analyst,
                       json={"kind": "missed_problem", "notes": "Vendor charged twice for delivery"}).status_code == 201

    result = client.get("/api/v1/accuracy", headers=analyst).json()
    assert (result["confirmed"], result["overridden"], result["flag_precision"]) == (1, 1, 0.5)
    assert (result["passed"], result["missed_reported"], result["missed_rate"]) == (1, 1, 1.0)
    assert client.get("/api/v1/accuracy", headers=headers("viewer-x", "viewer")).status_code == 401
