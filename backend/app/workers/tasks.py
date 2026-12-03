"""Celery tasks.

Failures are not retried automatically: ``execute_audit`` records any error on the
audit row (status ``failed``), and a user re-runs the audit. Redelivery of an
already-completed audit is a no-op (see ``audit_runner.execute_audit``).
"""
from app.services.audit_runner import execute_audit, index_policy_document
from app.workers.celery_app import celery_app


@celery_app.task(name="audit.run")
def run_audit_task(audit_id: str) -> str:
    execute_audit(audit_id)
    return audit_id


@celery_app.task(name="policy.index")
def index_policy_task(doc_id: str) -> str:
    index_policy_document(doc_id)
    return doc_id
