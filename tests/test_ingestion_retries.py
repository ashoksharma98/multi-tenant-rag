"""However often a task is killed, retried or delivered twice: one set of chunks, one charge."""

import asyncio
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.models.analytics import UsageLog
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.tenant import Tenant
from app.services.credits import CreditService
from app.services.embedding import AzureEmbeddingService
from app.services.ingestion import MAX_ATTEMPTS, DocumentProcessingError
from app.tasks.ingestion import process_document_task
from tests.conftest import Account, QueuedTask, tenant_session
from tests.fakes import FakeEmbeddingService
from tests.pdfs import IMAGE, make_pdf

TEXT = "Refunds are issued within thirty days of purchase. " * 15
MIXED_PDF = make_pdf([TEXT, IMAGE, TEXT + "Again.", ""])


async def _upload(client: AsyncClient, account: Account) -> Response:
    return await client.post(
        "/documents/upload", headers=account.headers, files={"file": ("mixed.pdf", MIXED_PDF)}
    )


async def _document(db: AsyncSession) -> Document:
    return (
        await db.execute(select(Document).execution_options(populate_existing=True))
    ).scalar_one()


async def _count(db: AsyncSession, model: type) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def _assert_ingested_exactly_once(db: AsyncSession, account: Account) -> None:
    doc = await _document(db)
    assert doc.status == DocumentStatus.COMPLETED
    assert doc.skipped_pages == [2, 4]
    rows = (
        await db.execute(
            select(DocumentChunk.chunk_index, DocumentChunk.page_number).order_by(
                DocumentChunk.chunk_index
            )
        )
    ).all()
    assert [index for index, _ in rows] == list(range(len(rows)))
    assert {page for _, page in rows} == {1, 3}
    log = (await db.execute(select(UsageLog))).scalar_one()
    balance = await db.execute(select(Tenant.credit_balance).where(Tenant.id == account.tenant_id))
    assert balance.scalar_one() == 200 - log.credits_charged


async def test_task_carries_only_ids_and_the_file_is_stored(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, task_queue: list[QueuedTask]
) -> None:
    await _upload(client, tenant_a)
    doc = await _document(db)
    assert task_queue[0].kwargs == {
        "document_id_str": str(doc.id),
        "tenant_id_str": str(tenant_a.tenant_id),
        "user_id_str": str(tenant_a.user_id),
    }
    assert storage.read(doc.file_path) == MIXED_PDF


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
@pytest.mark.parametrize("stage", ["embedding", "charge"])
async def test_interrupted_run_leaves_nothing_behind_and_a_rerun_completes(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    error: type[BaseException],
) -> None:
    await _upload(client, tenant_a)
    job = task_queue.pop()

    real_charge = CreditService.stage_charge

    async def charge_then_fail(self: CreditService, **kwargs: Any) -> None:
        await real_charge(self, **kwargs)
        await self.db.flush()  # chunks and charge are written, but not committed
        raise error

    async def fail(texts: list[str]) -> list[list[float]]:
        raise error

    with monkeypatch.context() as patch:
        if stage == "embedding":
            patch.setattr(embedder, "generate_embeddings", fail)
        else:
            patch.setattr(CreditService, "stage_charge", charge_then_fail)
        with pytest.raises(error):
            await job.run()
    assert (await _count(db, DocumentChunk), await _count(db, UsageLog)) == (0, 0)

    await job.run()
    await _assert_ingested_exactly_once(db, tenant_a)


_KILLED_WORKER = """
import asyncio, os, sys, uuid
from app.services.credits import CreditService
from app.tasks import ingestion
from tests.fakes import FakeEmbeddingService

real_charge = CreditService.stage_charge

async def charge_then_die(self, **kwargs):
    await real_charge(self, **kwargs)
    await self.db.flush()
    os._exit(9)  # no cleanup of any kind, like SIGKILL

CreditService.stage_charge = charge_then_die
ingestion.get_embedding_service = FakeEmbeddingService
asyncio.run(ingestion._async_process_document(*map(uuid.UUID, sys.argv[1:])))
"""


async def test_killed_worker_process_is_recovered_by_redelivery(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, task_queue: list[QueuedTask]
) -> None:
    await _upload(client, tenant_a)
    job = task_queue.pop()
    ids = [job.kwargs[f"{name}_id_str"] for name in ("document", "tenant", "user")]
    worker = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", _KILLED_WORKER, *ids],
        cwd=Path(__file__).parent.parent,
        timeout=60,
    )
    assert worker.returncode == 9
    assert (await _document(db)).status == DocumentStatus.PROCESSING
    assert (await _count(db, DocumentChunk), await _count(db, UsageLog)) == (0, 0)

    await job.run()
    await _assert_ingested_exactly_once(db, tenant_a)


async def test_simultaneous_and_repeated_deliveries_count_once(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
) -> None:
    await _upload(client, tenant_a)
    job = task_queue.pop()
    await asyncio.gather(job.run(), job.run())
    await _assert_ingested_exactly_once(db, tenant_a)

    calls = embedder.calls
    await job.run()
    assert embedder.calls == calls  # a settled document isn't embedded again
    await _assert_ingested_exactly_once(db, tenant_a)


async def test_retries_are_bounded_and_a_new_upload_starts_over(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
) -> None:
    await _upload(client, tenant_a)
    embedder.error = RuntimeError("secret-internal-hostname refused")
    # The real Celery task, in a thread because it starts its own event loop.
    # Eager mode retries at once instead of waiting for the backoff.
    result = await asyncio.to_thread(process_document_task.apply, kwargs=task_queue.pop().kwargs)
    assert result.failed()
    assert embedder.calls == MAX_ATTEMPTS

    doc = await _document(db)
    assert doc.status == DocumentStatus.FAILED
    assert doc.error_message and "secret-internal-hostname" not in doc.error_message

    embedder.error = None
    assert (await _upload(client, tenant_a)).status_code == 202
    await task_queue.pop().run()
    await _assert_ingested_exactly_once(db, tenant_a)


async def test_document_that_keeps_killing_its_worker_is_given_up(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
) -> None:
    await _upload(client, tenant_a)
    await db.execute(
        update(Document).values(status=DocumentStatus.PROCESSING, attempts=MAX_ATTEMPTS)
    )
    await db.commit()
    with pytest.raises(DocumentProcessingError):
        await task_queue.pop().run()
    assert embedder.calls == 0
    assert (await _document(db)).status == DocumentStatus.FAILED


async def test_upload_that_cannot_be_queued_fails_and_can_be_repeated(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broker_down(**kwargs: str) -> None:
        raise ConnectionError("redis is down")

    with monkeypatch.context() as patch:
        patch.setattr(process_document_task, "delay", broker_down)
        assert (await _upload(client, tenant_a)).status_code == 503
    assert (await _document(db)).status == DocumentStatus.FAILED

    assert (await _upload(client, tenant_a)).status_code == 202
    await task_queue.pop().run()
    await _assert_ingested_exactly_once(db, tenant_a)


async def test_stalled_document_is_requeued_by_a_new_upload(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, task_queue: list[QueuedTask]
) -> None:
    await _upload(client, tenant_a)
    task_queue.clear()  # the task is lost
    assert (await _upload(client, tenant_a)).json()["is_duplicate"] is True

    await db.execute(update(Document).values(updated_at=datetime.now(UTC) - timedelta(hours=1)))
    await db.commit()
    assert (await _upload(client, tenant_a)).status_code == 202
    await task_queue.pop().run()
    await _assert_ingested_exactly_once(db, tenant_a)


async def test_the_same_operation_cannot_be_charged_twice(
    db: AsyncSession, tenant_a: Account
) -> None:
    async def charge() -> None:
        async with tenant_session(tenant_a.tenant_id) as session:
            await CreditService(session).stage_charge(
                tenant_id=tenant_a.tenant_id,
                user_id=tenant_a.user_id,
                endpoint="test",
                query_text="q",
                prompt_tokens=1000,
                completion_tokens=0,
                embedding_tokens=0,
                chunks_retrieved=0,
                latency_ms=0.0,
                idempotency_key="op-1",
            )
            await session.commit()

    await charge()
    with pytest.raises(IntegrityError):
        await charge()
    balance = await db.execute(select(Tenant.credit_balance))
    assert balance.scalar_one() == 199
    assert await _count(db, UsageLog) == 1


@pytest.mark.parametrize("key", ["../outside", "a/../../outside", "", "."])
def test_storage_refuses_paths_outside_its_directory(key: str) -> None:
    with pytest.raises(ValueError):
        storage.save(key, b"x")


async def test_large_documents_are_embedded_in_batches_in_order() -> None:
    sizes: list[int] = []

    async def create(input: list[str], model: str) -> SimpleNamespace:
        sizes.append(len(input))
        return SimpleNamespace(data=[SimpleNamespace(embedding=[float(t)]) for t in input])

    service = AzureEmbeddingService()
    service.client = SimpleNamespace(embeddings=SimpleNamespace(create=create))  # type: ignore[assignment]
    vectors = await service.generate_embeddings([str(i) for i in range(600)])
    assert vectors == [[float(i)] for i in range(600)]
    assert sizes == [256, 256, 88]
