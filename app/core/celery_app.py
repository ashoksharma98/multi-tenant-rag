from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "rag_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_BROKER_URL,
    include=["app.tasks.ingestion"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=300,  # Hard timeout: 5 minutes max per task
    task_soft_time_limit=270,  # Soft timeout: raises SoftTimeLimitExceeded after 4.5 mins
    # Acknowledge after the work, not before, so that a task whose worker dies
    # is delivered again. Safe because ingestion can be repeated.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Redis hands an unacknowledged task to another worker after this long. It
    # must exceed the time limit plus the longest retry delay.
    broker_transport_options={"visibility_timeout": 900},
)
