import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.analytics import UsageLog
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.models.tenant import Tenant
from app.services.ingestion import DocumentProcessingError
from tests.conftest import Account, Ingest, QueuedTask
from tests.fakes import FakeEmbeddingService


async def _upload(client: AsyncClient, account: Account, name: str, data: bytes) -> Response:
    return await client.post(
        "/documents/upload", headers=account.headers, files={"file": (name, data)}
    )


async def _balance(db: AsyncSession, account: Account) -> int:
    return (
        await db.execute(select(Tenant.credit_balance).where(Tenant.id == account.tenant_id))
    ).scalar_one()


async def test_upload_is_processed_chunked_and_charged_once(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, ingest: Ingest
) -> None:
    before = await _balance(db, tenant_a)
    doc_id = await ingest(tenant_a, "word " * 600)

    detail = (await client.get(f"/documents/{doc_id}", headers=tenant_a.headers)).json()
    assert detail["status"] == "completed"
    assert [c["chunk_index"] for c in detail["chunks"]] == list(range(len(detail["chunks"])))
    assert len(detail["chunks"]) > 1

    log = (await db.execute(select(UsageLog))).scalar_one()
    assert log.endpoint == "documents.upload"
    assert await _balance(db, tenant_a) == before - log.credits_charged


async def test_reuploading_identical_content_does_no_new_work(
    client: AsyncClient, tenant_a: Account, task_queue: list[QueuedTask], ingest: Ingest
) -> None:
    doc_id = await ingest(tenant_a, "same bytes", name="first.txt")
    again = await _upload(client, tenant_a, "renamed.txt", b"same bytes")
    assert again.status_code == 200
    assert again.json()["is_duplicate"] is True
    assert again.json()["id"] == doc_id
    assert task_queue == []


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("malware.exe", b"MZ", 415),
        ("empty.txt", b"", 400),
        ("fake.pdf", b"not really a pdf", 400),
        ("big.txt", b"x" * (settings.MAX_UPLOAD_SIZE_BYTES + 1), 413),
    ],
    # Explicit ids: pytest would otherwise build one from the 10 MB payload.
    ids=["wrong-type", "empty", "not-a-pdf", "too-big"],
)
async def test_invalid_uploads_are_rejected_before_queueing(
    client: AsyncClient,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    name: str,
    data: bytes,
    status: int,
) -> None:
    assert (await _upload(client, tenant_a, name, data)).status_code == status
    assert task_queue == []


async def test_unprocessable_file_fails_with_reason_and_no_charge(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, task_queue: list[QueuedTask]
) -> None:
    before = await _balance(db, tenant_a)
    await _upload(client, tenant_a, "broken.pdf", b"%PDF-1.4 truncated")
    with pytest.raises(DocumentProcessingError):
        await task_queue.pop().run()

    doc = (await db.execute(select(Document))).scalar_one()
    assert doc.status == DocumentStatus.FAILED
    assert doc.error_message
    assert await _balance(db, tenant_a) == before


async def test_provider_outage_fails_safely_and_a_retry_recovers(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
) -> None:
    await _upload(client, tenant_a, "a.txt", b"hello world")
    job = task_queue.pop()

    embedder.error = RuntimeError("secret-internal-hostname refused")
    with pytest.raises(RuntimeError):
        await job.run()
    doc = (await db.execute(select(Document))).scalar_one()
    assert doc.status == DocumentStatus.FAILED
    assert "secret-internal-hostname" not in (doc.error_message or "")

    embedder.error = None
    await job.run()
    await db.refresh(doc)
    assert doc.status == DocumentStatus.COMPLETED
    chunks = (await db.execute(select(func.count()).select_from(DocumentChunk))).scalar_one()
    charges = (await db.execute(select(func.count()).select_from(UsageLog))).scalar_one()
    assert (chunks, charges) == (1, 1)
