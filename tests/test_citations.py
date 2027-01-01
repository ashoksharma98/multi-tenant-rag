import json
import uuid

import pytest
from httpx import AsyncClient

from app.models.document import DocumentChunk
from app.services.citations import resolve_citations, strip_citations
from app.services.extractor import DocumentExtractor, ExtractedPage
from app.services.ingestion import DocumentIngestionService
from tests.conftest import Account, Ingest, QueuedTask
from tests.fakes import FakeLLMService
from tests.pdfs import make_pdf


def _chunk(content: str, page: int | None = None) -> DocumentChunk:
    return DocumentChunk(
        id=uuid.uuid4(), document_id=uuid.uuid4(), content=content, page_number=page
    )


CHUNKS = [
    _chunk("Parcels ship daily. Refunds take thirty days. Call us anytime.", page=4),
    _chunk("Offices close at six."),
]


def test_valid_citations_carry_page_and_supporting_quote() -> None:
    answer = "Hello. Refunds arrive in thirty days [Chunk 1]. Offices close at six [Chunk 2]."
    result = resolve_citations(answer, CHUNKS)
    assert result.text == answer
    assert result.invalid_citations == []
    assert [(c.number, c.page_number, c.quote) for c in result.citations] == [
        (1, 4, "Refunds take thirty days."),
        (2, None, "Offices close at six."),
    ]
    assert result.citations[0].chunk_id == CHUNKS[0].id


@pytest.mark.parametrize(
    ("answer", "text", "valid", "invalid"),
    [
        ("Made up [Chunk 7].", "Made up.", [], [7]),
        ("Zero [Chunk 0] here.", "Zero here.", [], [0]),
        ("Mixed [Chunk 1, Chunk 9].", "Mixed [Chunk 1].", [1], [9]),
        ("Both [Chunk 1, 2].", "Both [Chunk 1][Chunk 2].", [1, 2], []),
        ("Header [Chunk 2 | Page 3 | Index: 8].", "Header [Chunk 2].", [2], []),
        ("Brackets 【Chunk 2】 and 【Chunk 5】.", "Brackets [Chunk 2] and.", [2], [5]),
        ("Copied 【05662e005d5b6c30 Chunk 1】.", "Copied [Chunk 1].", [1], []),
        ("None at all.", "None at all.", [], []),
    ],
)
def test_citations_of_unretrieved_chunks_are_removed(
    answer: str, text: str, valid: list[int], invalid: list[int]
) -> None:
    result = resolve_citations(answer, CHUNKS)
    assert (result.text, [c.number for c in result.citations], result.invalid_citations) == (
        text,
        valid,
        invalid,
    )


def test_strip_citations() -> None:
    assert strip_citations("A [Chunk 1]. B [chunks 2, 3]!") == "A. B!"
    assert strip_citations("A【05662e005d5b6c30 Chunk 1】.") == "A."


def test_long_quotes_are_shortened() -> None:
    quote = resolve_citations("x [Chunk 1]", [_chunk("word " * 200)]).citations[0].quote
    assert len(quote) <= 240 and quote.endswith("…")


def test_pdf_pages_keep_their_numbers_and_chunks_never_span_pages() -> None:
    pdf = make_pdf(["alpha " * 60 + "\n" + "alpha " * 60, "", "gamma ends"])
    pages = DocumentExtractor.extract_pages(pdf, "application/pdf")
    assert [p.number for p in pages] == [1, 2, 3]
    assert pages[1].text == ""

    service = DocumentIngestionService(db=None)  # type: ignore[arg-type]
    chunks = service.split_pages(pages, "application/pdf")
    assert [c.page_number for c in chunks if "alpha" in c.text] == [1, 1]
    assert [c.page_number for c in chunks if "gamma" in c.text] == [3]
    assert not any("alpha" in c.text and "gamma" in c.text for c in chunks)


def test_markdown_chunks_record_the_heading_they_start_under() -> None:
    text = f"{'intro ' * 80}\n\n# One\n\n{'aaa ' * 110}\n\n## Two ##\n\n{'bbb ' * 110}"
    service = DocumentIngestionService(db=None)  # type: ignore[arg-type]
    pages = [ExtractedPage(None, text)]
    chunks = service.split_pages(pages, "text/markdown")
    sections = {
        word: {c.section for c in chunks if word in c.text} for word in ("intro", "aaa", "bbb")
    }
    assert sections == {"intro": {None}, "aaa": {"One"}, "bbb": {"Two"}}
    # A "#" in plain text isn't a heading.
    assert {c.section for c in service.split_pages(pages, "text/plain")} == {None}


def test_markdown_chunk_that_starts_before_the_first_heading_has_no_section() -> None:
    service = DocumentIngestionService(db=None)  # type: ignore[arg-type]
    [chunk] = service.split_pages([ExtractedPage(None, "intro\n\n# One\n\naaa")], "text/markdown")
    assert chunk.section is None


async def _upload_pdf(client: AsyncClient, account: Account, queue: list[QueuedTask]) -> None:
    pdf = make_pdf(
        ["Parcels are shipped every single day.", "Refunds are issued within thirty days."]
    )
    response = await client.post(
        "/documents/upload", headers=account.headers, files={"file": ("terms.pdf", pdf)}
    )
    assert response.status_code == 202
    await queue.pop().run()


async def test_answer_returns_page_quote_and_drops_invented_citation(
    client: AsyncClient, tenant_a: Account, task_queue: list[QueuedTask], llm: FakeLLMService
) -> None:
    await _upload_pdf(client, tenant_a, task_queue)
    llm.tokens = ("Refunds are issued within thirty days [Chunk 1]. ", "Also free [Chunk 8].")
    question = {"query": "When are refunds issued?"}

    body = (await client.post("/rag/chat", headers=tenant_a.headers, json=question)).json()
    assert body["answer"] == "Refunds are issued within thirty days [Chunk 1]. Also free."
    assert body["invalid_citations"] == [8]
    [citation] = body["citations"]
    assert (citation["page_number"], citation["quote"]) == (
        2,
        "Refunds are issued within thirty days.",
    )
    assert citation["chunk_id"] == body["sources"][0]["chunk_id"]
    assert "[Chunk 1 | Page 2]" in llm.calls[0][-1]["content"]

    stream = await client.post(
        "/rag/chat", headers=tenant_a.headers, json={**question, "stream": True}
    )
    frame = next(f for f in stream.text.split("\n\n") if f.startswith("event: citations"))
    data = json.loads(frame.split("data: ")[1])
    assert data == {"citations": [citation], "invalid_citations": [8]}


async def test_chat_stores_checked_answer_and_hides_old_citations_from_the_model(
    client: AsyncClient, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    session = await client.post("/chat/sessions", headers=tenant_a.headers, json={})
    path = f"/chat/sessions/{session.json()['id']}"
    llm.tokens = ("Thirty days [Chunk 1][Chunk 6].",)

    for _ in range(2):
        sent = await client.post(
            f"{path}/messages", headers=tenant_a.headers, json={"message": "refunds?"}
        )
    assert sent.json()["assistant_response"] == "Thirty days [Chunk 1]."
    assert sent.json()["invalid_citations"] == [6]
    detail = (await client.get(path, headers=tenant_a.headers)).json()
    assert detail["messages"][1]["content"] == "Thirty days [Chunk 1]."
    # In the second request, the first answer's chunk numbers would be wrong.
    assert llm.calls[1][2] == {"role": "assistant", "content": "Thirty days."}
