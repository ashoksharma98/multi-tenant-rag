import json
import uuid

from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics import UsageLog
from app.models.document import Document, DocumentChunk
from app.services.retrieval import HybridSearchService
from tests.conftest import Account, Ingest, tenant_session
from tests.fakes import EMBEDDING_DIM, FakeEmbeddingService, FakeLLMService


async def test_search_ranks_the_matching_document_first(
    client: AsyncClient, tenant_a: Account, ingest: Ingest
) -> None:
    await ingest(tenant_a, "Bananas are rich in potassium.", "fruit.txt")
    expected = await ingest(tenant_a, "Refunds are issued within thirty days.", "refunds.txt")
    response = await client.post(
        "/search", headers=tenant_a.headers, json={"query": "refunds issued", "top_k": 2}
    )
    assert response.json()["results"][0]["document_id"] == expected


async def test_keyword_search_matches_word_stems(
    tenant_a: Account, ingest: Ingest, embedder: FakeEmbeddingService
) -> None:
    await ingest(tenant_a, "The contract was terminated early.")
    async with tenant_session(tenant_a.tenant_id) as session:
        service = HybridSearchService(session, embedder)
        for query, hits in (("termination", 1), ("zebra", 0)):
            assert len(await service._keyword_search(query, tenant_a.tenant_id, 5)) == hits


async def test_keyword_search_accepts_any_characters(
    tenant_a: Account, embedder: FakeEmbeddingService
) -> None:
    async with tenant_session(tenant_a.tenant_id) as session:
        service = HybridSearchService(session, embedder)
        for query in (
            "a & | ! b",
            "((",
            "refund:*",
            "x <-> y",
            "it's \\ \"open",
            "the of",
            "'; --",
        ):
            assert await service._keyword_search(query, tenant_a.tenant_id, 5) == []


def test_keyword_search_uses_the_stored_vector() -> None:
    """to_tsvector() in the query re-parses every chunk: about 50x slower on 40,000."""
    sql = str(HybridSearchService._keyword_statement("q", uuid.uuid4(), 5).compile())
    assert "document_chunks.search_vector @@" in sql
    assert "to_tsvector" not in sql


async def test_small_tenant_gets_k_results_from_a_shared_vector_index(
    db: AsyncSession, tenant_a: Account, tenant_b: Account, embedder: FakeEmbeddingService
) -> None:
    """Tenant B's 300 chunks are all nearer to the query than any of tenant A's 10."""

    def vector(*axes: int) -> list[float]:
        return [1.0 if i in axes else 0.0 for i in range(EMBEDDING_DIM)]

    for account, count, main_axis in ((tenant_b, 300, 0), (tenant_a, 10, 1000)):
        document = Document(
            id=uuid.uuid4(),
            title="d",
            file_path="d",
            file_type="text/plain",
            file_size_bytes=1,
            tenant_id=account.tenant_id,
        )
        db.add(document)
        await db.flush()
        db.add_all(
            DocumentChunk(
                chunk_index=i,
                content="x",
                embedding=vector(main_axis, main_axis + 1 + i),
                document_id=document.id,
                tenant_id=account.tenant_id,
            )
            for i in range(count)
        )
    await db.commit()

    query = vector(0)
    async with tenant_session(tenant_a.tenant_id) as session:
        # The planner may avoid the index on a table this small; force it.
        for option in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
            await session.execute(text(f"SET LOCAL {option} = off"))
        plain = (
            select(DocumentChunk.id)
            .order_by(DocumentChunk.embedding.cosine_distance(query))
            .limit(10)
        )
        # Proves the setup triggers the problem, so the check below means something.
        assert len((await session.execute(plain)).all()) < 10

        service = HybridSearchService(session, embedder)
        assert len(await service._vector_search(query, tenant_a.tenant_id, 10)) == 10


async def test_rag_answer_sends_context_to_the_model_and_returns_sources(
    client: AsyncClient, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    doc_id = await ingest(tenant_a, "Refunds are issued within thirty days.")
    response = await client.post(
        "/rag/chat", headers=tenant_a.headers, json={"query": "When are refunds issued?"}
    )
    assert response.status_code == 200
    assert response.json()["sources"][0]["document_id"] == doc_id
    assert "thirty days" in llm.calls[0][-1]["content"]


async def test_rag_stream_emits_sources_tokens_done_and_is_charged(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    response = await client.post(
        "/rag/chat",
        headers=tenant_a.headers,
        json={"query": "When are refunds issued?", "stream": True},
    )
    frames = [f.split("\n") for f in response.text.strip().split("\n\n")]
    events = [f[0].removeprefix("event: ") for f in frames]
    assert events == ["sources", *["token"] * len(llm.tokens), "citations", "done"]
    streamed = [json.loads(f[1].removeprefix("data: ")) for f in frames[1:-2]]
    assert "".join(t["token"] for t in streamed) == "".join(llm.tokens)

    charge = await db.execute(select(UsageLog).where(UsageLog.endpoint == "rag.chat.stream"))
    assert charge.scalar_one().credits_charged > 0


async def test_chat_history_is_persisted_and_resent(
    client: AsyncClient, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    session = await client.post("/chat/sessions", headers=tenant_a.headers, json={})
    path = f"/chat/sessions/{session.json()['id']}"
    for message in ("When are refunds issued?", "second question"):
        sent = await client.post(
            f"{path}/messages", headers=tenant_a.headers, json={"message": message}
        )
        assert sent.status_code == 200
    assert [m["role"] for m in llm.calls[1]] == ["system", "user", "assistant", "user"]
    detail = await client.get(path, headers=tenant_a.headers)
    assert len(detail.json()["messages"]) == 4
