"""Celery application: background audit & indexing jobs."""
from celery import Celery
from celery.signals import worker_process_init

from app.core.config import settings

celery_app = Celery(
    "auditor",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_soft_time_limit=540,
    broker_connection_retry_on_startup=True,
)


@worker_process_init.connect
def _warm_up_orchestrator(**_kwargs) -> None:
    """Load the orchestration framework when a worker process starts, not inside the
    first audit it runs (see app.agents.orchestrator.warm_up)."""
    from app.agents.orchestrator import warm_up_in_background
    warm_up_in_background()
