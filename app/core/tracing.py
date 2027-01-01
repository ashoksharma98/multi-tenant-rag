"""
OpenTelemetry tracing. Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set; until
then every span is a no-op. Any OTLP backend works (Jaeger, Tempo, Langfuse...).

Spans hold counts, scores, models and timings, never question, answer or
document text: traces usually go to a third party.
"""

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.core.config import settings
from app.core.logging import current_context

tracer = trace.get_tracer("app")


class ContextAttributes(SpanProcessor):
    """Puts the request id, tenant and user on every span, as in the logs."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        span.set_attributes({f"app.{k}": v for k, v in current_context().items()})


def flush_traces() -> None:
    provider = trace.get_tracer_provider()
    if isinstance(provider, TracerProvider):
        provider.force_flush(5000)


def configure_tracing(service_name: str, app: FastAPI | None = None) -> None:
    if not settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        return
    pairs = [h.split("=", 1) for h in settings.OTEL_EXPORTER_OTLP_HEADERS.split(",") if "=" in h]
    exporter = OTLPSpanExporter(
        endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip("/") + "/v1/traces",
        headers={name.strip(): value.strip() for name, value in pairs},
    )
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(ContextAttributes())
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    if app is not None:
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls="health,ready",
            exclude_spans=["send", "receive"],  # otherwise one span per streamed token
        )
