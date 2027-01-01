"""
Structured logs: one JSON object per line, carrying the request id, tenant and
user of whatever is being handled. Never log question, answer or document text.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

from opentelemetry import trace

from app.core.config import settings

# A dict that is filled in as a request proceeds, not replaced: middleware runs
# parts of a request in other tasks, which copy the variable but share the dict.
_context: ContextVar[dict[str, str] | None] = ContextVar("log_context", default=None)

# Attributes every LogRecord has; anything else came in through `extra=`.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "taskName",
    "color_message",
}


def start_context(**values: str) -> None:
    _context.set({})
    bind(**values)


def bind(**values: str) -> None:
    """Adds to the current request's or task's context, if there is one."""
    context = _context.get()
    if context is not None:
        context.update(values)
        # The span around the whole request started before these were known.
        trace.get_current_span().set_attributes({f"app.{k}": v for k, v in values.items()})


def current_context() -> dict[str, str]:
    return dict(_context.get() or {})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **current_context(),
        }
        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            entry["trace_id"] = format(span.trace_id, "032x")
        entry |= {k: v for k, v in vars(record).items() if k not in _STANDARD}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    if settings.LOG_FORMAT == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.LOG_LEVEL.upper())

    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Replaced by our own line per request, which has the context.
    logging.getLogger("uvicorn.access").disabled = True
    # These log every outgoing provider request at INFO.
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
