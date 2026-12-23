"""PDF pages without a usable text layer are skipped, reported and never charged."""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics import UsageLog
from app.models.document import DocumentChunk
from app.models.tenant import Tenant
from app.schemas.document import format_page_ranges
from app.services.extractor import ExtractedPage
from app.services.ingestion import DocumentProcessingError
from tests.conftest import Account, QueuedTask
from tests.fakes import FakeEmbeddingService
from tests.pdfs import IMAGE, make_pdf

TEXT = "Refunds are issued within thirty days of purchase. " * 5


async def _upload(client: AsyncClient, account: Account, pages: list[str | object]) -> str:
    response = await client.post(
        "/documents/upload",
        headers=account.headers,
        files={"file": ("scan.pdf", make_pdf(pages))},
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


async def _detail(client: AsyncClient, account: Account, doc_id: str) -> dict:
    return (await client.get(f"/documents/{doc_id}", headers=account.headers)).json()


async def _balance(db: AsyncSession, account: Account) -> int:
    return (
        await db.execute(select(Tenant.credit_balance).where(Tenant.id == account.tenant_id))
    ).scalar_one()


@pytest.mark.parametrize(
    "pages",
    [["", ""], [IMAGE, IMAGE], ["Page 1 of 2", "Signature ______________________________"]],
    ids=["blank", "images", "stray-labels"],
)
async def test_pdf_without_usable_pages_fails_and_is_not_charged(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
    pages: list[str | object],
) -> None:
    before = await _balance(db, tenant_a)
    doc_id = await _upload(client, tenant_a, pages)
    with pytest.raises(DocumentProcessingError):
        await task_queue.pop().run()

    detail = await _detail(client, tenant_a, doc_id)
    assert detail["status"] == "failed"
    assert "scanned PDFs are not supported yet" in detail["error_message"]
    assert detail["chunks"] == []
    assert embedder.calls == 0
    assert await _balance(db, tenant_a) == before
    assert (await db.execute(select(func.count()).select_from(UsageLog))).scalar_one() == 0


async def test_mixed_pdf_indexes_and_charges_only_the_usable_pages(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    tenant_b: Account,
    task_queue: list[QueuedTask],
) -> None:
    mixed = await _upload(client, tenant_a, [TEXT, IMAGE, "Page 3", TEXT + "Again.", "", IMAGE])
    await task_queue.pop().run()
    # The same usable text with nothing to skip must cost exactly the same.
    clean = await _upload(client, tenant_b, [TEXT, TEXT + "Again."])
    await task_queue.pop().run()

    detail = await _detail(client, tenant_a, mixed)
    assert detail["status"] == "completed"
    assert detail["skipped_pages"] == [2, 3, 5, 6]
    assert detail["warning"] == (
        "Pages 2-3, 5-6 had little or no extractable text and were not indexed."
    )
    assert {c["page_number"] for c in detail["chunks"]} == {1, 4}

    listed = (await client.get("/documents", headers=tenant_a.headers)).json()
    assert listed[0]["warning"] == detail["warning"]

    clean_detail = await _detail(client, tenant_b, clean)
    assert (clean_detail["skipped_pages"], clean_detail["warning"]) == ([], None)
    assert [c["content"] for c in detail["chunks"]] == [
        c["content"] for c in clean_detail["chunks"]
    ]
    usage = {
        log.tenant_id: (log.total_tokens, log.credits_charged)
        for log in (await db.execute(select(UsageLog))).scalars()
    }
    assert usage[tenant_a.tenant_id] == usage[tenant_b.tenant_id]
    assert usage[tenant_a.tenant_id][1] > 0


async def test_normal_pdf_reports_its_one_blank_page(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, task_queue: list[QueuedTask]
) -> None:
    doc_id = await _upload(client, tenant_a, [TEXT, "", TEXT + "End."])
    await task_queue.pop().run()
    detail = await _detail(client, tenant_a, doc_id)
    assert detail["skipped_pages"] == [2]
    assert detail["warning"] == "Page 2 had little or no extractable text and was not indexed."
    stored = await db.execute(select(func.count()).select_from(DocumentChunk))
    assert stored.scalar_one() == len(detail["chunks"]) > 0


def test_only_letters_and_digits_count_towards_a_usable_page() -> None:
    assert not ExtractedPage(1, "." * 500 + "a" * 29).is_usable(30)
    assert ExtractedPage(1, "é1" * 15).is_usable(30)
    # The threshold is for PDF pages: a short text file is fine.
    assert ExtractedPage(None, "hi").is_usable(30)
    assert not ExtractedPage(None, " \n--").is_usable(30)


def test_format_page_ranges() -> None:
    assert format_page_ranges([12, 3, 7, 8, 9, 10, 11]) == "3, 7-12"
