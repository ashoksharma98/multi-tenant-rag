from typing import Any

from celery import Celery, signals
from opentelemetry import context, propagate, trace

from app.core.config import settings
from app.core.logging import configure_logging, current_context, start_context
from app.core.tracing import configure_tracing, flush_traces, tracer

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


@signals.setup_logging.connect
def _setup_logging(**_: Any) -> None:
    configure_logging()  # connecting this signal stops Celery installing its own


@signals.worker_process_init.connect
def _setup_tracing(**_: Any) -> None:
    configure_tracing("worker")  # after the fork: the exporter's thread doesn't survive one


@signals.worker_process_shutdown.connect
def _flush_tracing(**_: Any) -> None:
    flush_traces()  # worker processes exit without running the exporter's own cleanup


@signals.before_task_publish.connect
def _attach_context(headers: dict[str, Any], **_: Any) -> None:
    """Sends the request id and trace along, so an upload can be followed into the worker."""
    headers["request_id"] = current_context().get("request_id")
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    headers["trace_context"] = carrier


@signals.task_prerun.connect
def _enter_task(task_id: str, task: Any, kwargs: dict[str, Any], **_: Any) -> None:
    values = {
        "request_id": getattr(task.request, "request_id", None),
        "task_id": task_id,
        "tenant_id": kwargs.get("tenant_id_str"),
        "user_id": kwargs.get("user_id_str"),
        "document_id": kwargs.get("document_id_str"),
    }
    start_context(**{name: value for name, value in values.items() if value})
    parent = propagate.extract(getattr(task.request, "trace_context", None) or {})
    span = tracer.start_span(f"task {task.name.rsplit('.', 1)[-1]}", context=parent)
    task.request.span = span
    task.request.span_token = context.attach(trace.set_span_in_context(span, parent))


@signals.task_postrun.connect
def _leave_task(task: Any, state: str | None = None, **_: Any) -> None:
    span = getattr(task.request, "span", None)
    if span is not None:
        span.set_attribute("celery.state", state or "")
        context.detach(task.request.span_token)
        span.end()
    start_context()
