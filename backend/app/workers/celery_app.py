from celery import Celery

from app.core.config import get_settings

settings = get_settings()
redis_url = settings.redis_url.get_secret_value()

celery_app = Celery("autodash", broker=redis_url, backend=redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    task_default_queue="workflows",
    beat_schedule={
        "dispatch-schedules": {"task": "workflows.dispatch_due", "schedule": 60.0},
        "requeue-orphans": {"task": "workflows.requeue_orphans", "schedule": 60.0},
        "recover-stale": {"task": "workflows.recover_stale", "schedule": 60.0},
        "purge-oauth-states": {"task": "workflows.purge_oauth_states", "schedule": 3600.0},
        "apply-retention": {"task": "maintenance.apply_retention", "schedule": 86400.0},
    },
)

import app.workers.tasks  # noqa: E402,F401
