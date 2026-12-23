"""Request ids, log lines, traces, cost records and /ready."""

import json
import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import readiness
from app.core.circuit_breaker import CircuitBreaker
from app.core.config import settings
from app.core.logging import JsonFormatter, start_context
from app.core.redis_client import get_redis
from app.core.tracing import ContextAttributes
from app.main import app as fastapi_app
from app.models.analytics import UsageLog
from app.services.credits import estimate_cost_usd
from app.services.llm import FailoverLLMService, LLMCall
from app.usage_report import usage_by_tenant
from tests.conftest import Account, Ingest, tenant_session
from tests.fakes import FakeEmbeddingService, FakeLLMService

QUESTION = "When are refunds issued?"
DOCUMENT = "Refunds are issued within thirty days."


class _LogLines(logging.Handler):
    """Formats on emit, as the real handler does: the context changes later."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.raw: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.raw.append(self.format(record))

    def access(self) -> list[dict[str, object]]:
        lines = [json.loads(line) for line in self.raw]
        return [line for line in lines if line["logger"] == "app.access"]


@pytest.fixture
def logs() -> Iterator[_LogLines]:
    handler, root = _LogLines(), logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield handler
    root.removeHandler(handler)
    root.setLevel(level)


@pytest.fixture(scope="session")
def _exporter() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(ContextAttributes())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)  # can only be done once per process
    return exporter


@pytest.fixture
def spans(_exporter: InMemorySpanExporter) -> InMemorySpanExporter:
    _exporter.clear()
    return _exporter


async def _ask(client: AsyncClient, account: Account, **extra: object) -> str:
    response = await client.post(
        "/rag/chat", headers=account.headers, json={"query": QUESTION, **extra}
    )
    assert response.status_code == 200, response.text
    return response.headers["X-Request-ID"]


async def test_request_id_links_response_log_and_usage(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, ingest: Ingest, logs: _LogLines
) -> None:
    await ingest(tenant_a, DOCUMENT)
    for stream in (False, True):
        logs.raw.clear()
        request_id = await _ask(client, tenant_a, stream=stream)
        (line,) = logs.access()
        assert line["request_id"] == request_id
        assert line["tenant_id"] == str(tenant_a.tenant_id)
        assert line["user_id"] == str(tenant_a.user_id)
        assert line["status"] == 200
        usage = await db.scalar(select(UsageLog).where(UsageLog.request_id == request_id))
        assert usage is not None and usage.llm_model == "fake-model"


async def test_one_requests_context_does_not_leak_into_the_next(
    client: AsyncClient, tenant_a: Account, logs: _LogLines
) -> None:
    await client.get("/documents", headers=tenant_a.headers)
    await client.get("/documents")
    first, second = logs.access()
    assert "tenant_id" in first
    assert "tenant_id" not in second
    assert first["request_id"] != second["request_id"]


@pytest.mark.parametrize(
    ("given", "kept"), [("proxy-id.12345", True), ("bad id\twith spaces", False), ("x" * 65, False)]
)
async def test_callers_request_id_is_kept_only_if_safe(
    client: AsyncClient, given: str, kept: bool
) -> None:
    response = await client.get("/documents", headers={"X-Request-ID": given})
    assert (response.headers["X-Request-ID"] == given) is kept


async def test_unhandled_error_returns_the_id_of_the_logged_traceback(
    client: AsyncClient, tenant_a: Account, embedder: FakeEmbeddingService, logs: _LogLines
) -> None:
    embedder.error = RuntimeError("boom")
    transport = ASGITransport(app=fastapi_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test/api/v1") as http:
        response = await http.post("/search", headers=tenant_a.headers, json={"query": "x"})
    assert response.status_code == 500
    request_id = response.json()["request_id"]
    assert request_id == response.headers["X-Request-ID"]
    assert "boom" not in response.text
    tracebacks = [json.loads(x) for x in logs.raw if "exception" in json.loads(x)]
    assert any(t["request_id"] == request_id and "boom" in t["exception"] for t in tracebacks)


async def test_traces_cover_retrieval_and_carry_the_tenant(
    spans: InMemorySpanExporter, client: AsyncClient, tenant_a: Account, ingest: Ingest
) -> None:
    await ingest(tenant_a, DOCUMENT)
    spans.clear()
    request_id = await _ask(client, tenant_a)
    by_name = {s.name: s for s in spans.get_finished_spans()}
    retrieval = by_name["retrieval"]
    assert retrieval.attributes and retrieval.attributes["chunks"] == 1
    for name in ("embed question", "vector search", "keyword search"):
        span = by_name[name]
        assert span.parent and span.parent.span_id == retrieval.context.span_id
        assert span.attributes
        assert span.attributes["app.request_id"] == request_id
        assert span.attributes["app.tenant_id"] == str(tenant_a.tenant_id)


@pytest.mark.parametrize("stream", [False, True])
async def test_llm_spans_show_the_failover_and_who_answered(
    clean_state: None, spans: InMemorySpanExporter, stream: bool
) -> None:
    primary, backup = FakeLLMService(fail_after=0), FakeLLMService(("b",))
    primary.model, backup.model = "model-a", "model-b"
    service = FailoverLLMService(
        [("primary", primary), ("backup", backup)],
        CircuitBreaker(get_redis(), failure_threshold=2, cooldown_seconds=30),
    )
    call, messages = LLMCall(), [{"role": "user", "content": QUESTION}]
    if stream:
        assert [t async for t in service.stream_response(messages, call=call)] == ["b"]
    else:
        assert await service.generate_response(messages, call=call) == "b"
    assert call.model == "model-b"
    seen = [((s.attributes or {})["llm.model"], s.status.is_ok) for s in spans.get_finished_spans()]
    assert seen == [("model-a", False), ("model-b", True)]


async def test_no_question_or_document_text_in_logs_or_traces(
    client: AsyncClient,
    tenant_a: Account,
    ingest: Ingest,
    logs: _LogLines,
    spans: InMemorySpanExporter,
) -> None:
    await ingest(tenant_a, DOCUMENT)
    await _ask(client, tenant_a)
    await _ask(client, tenant_a, stream=True)
    output = "".join(logs.raw) + "".join(s.to_json() for s in spans.get_finished_spans())
    assert "rag/chat" in output
    assert "refunds" not in output.lower()


async def test_database_errors_do_not_quote_their_parameters(tenant_a: Account) -> None:
    async with tenant_session(tenant_a.tenant_id) as session:
        with pytest.raises(DBAPIError) as error:
            await session.execute(text("SELECT nope WHERE 'x' = :q"), {"q": QUESTION})
    assert QUESTION not in str(error.value)


def test_cost_is_unknown_unless_every_model_has_a_price(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MODEL_PRICES_USD_PER_1M", {"m": (1.0, 2.0), "e": (0.1, 0.0)})
    assert estimate_cost_usd({"m": (1000, 500), "e": (100, 0)}) == Decimal("0.002010")
    assert estimate_cost_usd({None: (0, 0), "e": (100, 0)}) == Decimal("0.000010")
    assert estimate_cost_usd({"other": (1000, 500), "e": (100, 0)}) is None


async def test_usage_report_matches_the_ledger(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    tenant_b: Account,
    ingest: Ingest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prices = {"fake-model": (1.0, 2.0), settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT: (0.1, 0.0)}
    monkeypatch.setattr(settings, "MODEL_PRICES_USD_PER_1M", prices)
    await ingest(tenant_a, DOCUMENT)
    await _ask(client, tenant_a)
    monkeypatch.setattr(settings, "MODEL_PRICES_USD_PER_1M", {})
    await ingest(tenant_b, DOCUMENT)

    since = datetime.now(UTC) - timedelta(days=1)
    rows = {r.name: r for r in await usage_by_tenant(db, since)}
    a, b = rows["Alice Inc"], rows["Bob Inc"]
    assert (a.requests, a.unpriced, b.requests, b.unpriced) == (2, 0, 1, 1)
    assert a.cost_usd > 0 and b.cost_usd == 0
    assert a.credits == a.ledger_credits > 0
    assert b.credits == b.ledger_credits > 0

    # What we pay is for operators, not for tenants.
    listed = (await client.get("/analytics/logs", headers=tenant_a.headers)).json()
    assert listed and "cost_usd" not in listed[0]


@pytest.mark.parametrize(
    ("down", "status", "state"),
    [
        (None, 200, "ready"),
        ("redis", 200, "degraded"),
        ("groq", 200, "degraded"),
        ("database", 503, "unavailable"),
    ],
)
async def test_ready(
    monkeypatch: pytest.MonkeyPatch, down: str | None, status: int, state: str
) -> None:
    async def works() -> None: ...

    async def fails() -> None:
        raise ConnectionError

    names = ("database", "redis", "groq")
    monkeypatch.setattr(readiness, "_cache", {})
    monkeypatch.setattr(
        readiness, "_checks", lambda: {n: fails if n == down else works for n in names}
    )
    async with AsyncClient(
        transport=ASGITransport(app=fastapi_app), base_url="http://test"
    ) as http:
        response = await http.get("/ready")
    assert response.status_code == status
    assert response.json() == {"status": state, "checks": {n: n != down for n in names}}


async def test_ready_checks_the_real_database_and_redis(
    clean_state: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(readiness, "_cache", {})
    monkeypatch.setattr(settings, "GROQ_API_KEY", None)
    # Configured as an unreachable local port in the tests.
    assert await readiness.check_readiness() == (
        "degraded",
        {"database": True, "redis": True, "azure_openai": False},
    )


def test_log_line_is_valid_json_with_newlines_and_odd_values() -> None:
    start_context(request_id="r1")
    record = logging.makeLogRecord({"msg": "a\nb", "levelname": "INFO", "odd": uuid.UUID(int=1)})
    line = JsonFormatter().format(record)
    start_context()
    assert "\n" not in line
    assert json.loads(line)["message"] == "a\nb"
    assert json.loads(line)["odd"] == str(uuid.UUID(int=1))
