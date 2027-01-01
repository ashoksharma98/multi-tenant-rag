import asyncio

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.models.analytics import UsageLog
from app.models.document import Document, DocumentChunk
from app.models.user import User, UserRole
from tests.conftest import Account, Ingest, QueuedTask
from tests.fakes import FakeEmbeddingService, embed


async def _count(db: AsyncSession, model: type) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_delete_removes_document_chunks_and_file(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, ingest: Ingest
) -> None:
    doc_id = await ingest(tenant_a, "Refunds are issued within thirty days.")
    key = (await db.execute(select(Document.file_path))).scalar_one()
    assert storage.read(key)

    deleted = await client.delete(f"/documents/{doc_id}", headers=tenant_a.headers)
    assert deleted.status_code == 204
    assert (await _count(db, Document), await _count(db, DocumentChunk)) == (0, 0)
    with pytest.raises(FileNotFoundError):
        storage.read(key)
    found = await client.post("/search", headers=tenant_a.headers, json={"query": "refunds"})
    assert found.json()["results"] == []

    again = await client.delete(f"/documents/{doc_id}", headers=tenant_a.headers)
    assert again.status_code == 404
    # The same content is new again, not a duplicate.
    assert await ingest(tenant_a, "Refunds are issued within thirty days.") != doc_id


async def test_only_admins_of_the_same_tenant_can_delete(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    tenant_b: Account,
    ingest: Ingest,
) -> None:
    doc_id = await ingest(tenant_a, "Refunds are issued within thirty days.")
    path = f"/documents/{doc_id}"
    assert (await client.delete(path, headers=tenant_b.headers)).status_code == 404

    await db.execute(update(User).where(User.id == tenant_a.user_id).values(role=UserRole.MEMBER))
    await db.commit()
    assert (await client.delete(path, headers=tenant_a.headers)).status_code == 403
    key = (await db.execute(select(Document.file_path))).scalar_one()
    assert storage.read(key)


async def test_deleting_during_processing_leaves_no_chunks_and_no_charge(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload = await client.post(
        "/documents/upload", headers=tenant_a.headers, files={"file": ("a.txt", b"some text")}
    )
    embedding, deleted = asyncio.Event(), asyncio.Event()

    async def slow_embedding(texts: list[str]) -> list[list[float]]:
        embedding.set()
        await deleted.wait()
        return [embed(t) for t in texts]

    monkeypatch.setattr(embedder, "generate_embeddings", slow_embedding)
    job = asyncio.create_task(task_queue.pop().run())
    await asyncio.wait_for(embedding.wait(), 20)
    response = await client.delete(f"/documents/{upload.json()['id']}", headers=tenant_a.headers)
    assert response.status_code == 204
    deleted.set()
    await job
    assert (await _count(db, DocumentChunk), await _count(db, UsageLog)) == (0, 0)
