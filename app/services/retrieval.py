import logging
import math
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_embedding_service, get_tenant_db
from app.core.config import settings
from app.core.tracing import tracer
from app.models.document import DocumentChunk
from app.services.embedding import BaseEmbeddingService
from app.services.reranker import CrossEncoderReranker, get_reranker

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Retrieval:
    chunks: list[tuple[DocumentChunk, float]]  # with rank fusion scores, best first
    # Fusion scores depend only on rank, so the top one is about the same for
    # good and hopeless matches. These two say how good the match really is.
    best_similarity: float  # cosine; -1 when nothing was found
    keyword_match: bool

    def is_weak(self, min_similarity: float) -> bool:
        # Codes and form numbers embed poorly ("form EX-7" scores 0.29), so an
        # exact keyword match is enough on its own.
        return not self.keyword_match and self.best_similarity < min_similarity


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    norms = math.hypot(*a) * math.hypot(*b)
    return math.sumprod(a, b) / norms if norms else 0.0


class HybridSearchService:
    """
    Executes hybrid retrieval combining dense vector similarity (pgvector)
    and sparse keyword search (TSVector) with Reciprocal Rank Fusion (RRF),
    optionally reordered by a cross-encoder.
    """

    def __init__(self, db: AsyncSession, embedding_service: BaseEmbeddingService, rrf_k: int = 60):
        self.db = db
        self.embedding_service = embedding_service
        self.rrf_k = rrf_k

    async def search(
        self, query: str, tenant_id: uuid.UUID, top_k: int = 5
    ) -> list[tuple[DocumentChunk, float]]:
        return (await self.retrieve(query, tenant_id, top_k)).chunks

    async def retrieve(self, query: str, tenant_id: uuid.UUID, top_k: int = 5) -> Retrieval:
        with tracer.start_as_current_span("retrieval", attributes={"top_k": top_k}) as span:
            found = await self._retrieve(query, tenant_id, top_k)
            span.set_attributes(
                {
                    "chunks": len(found.chunks),
                    "best_similarity": found.best_similarity,
                    "keyword_match": found.keyword_match,
                }
            )
            return found

    async def _retrieve(self, query: str, tenant_id: uuid.UUID, top_k: int) -> Retrieval:
        if not query.strip():
            return Retrieval([], -1.0, False)

        reranker = get_reranker()
        # A reranker can only promote what it is given, so fetch more for it.
        fetch_k = max(top_k, settings.RERANK_CANDIDATES) if reranker else top_k

        with tracer.start_as_current_span("embed question"):
            query_vector = await self.embedding_service.generate_single_embedding(query)

        with tracer.start_as_current_span("vector search"):
            vector_candidates = await self._vector_search(
                query_vector=query_vector, tenant_id=tenant_id, limit=fetch_k * 3
            )

        with tracer.start_as_current_span("keyword search"):
            keyword_candidates = await self._keyword_search(
                query_text=query, tenant_id=tenant_id, limit=fetch_k * 3
            )

        rrf_results = self._apply_rrf(
            vector_results=vector_candidates, keyword_results=keyword_candidates, top_k=fetch_k
        )
        if reranker:
            with tracer.start_as_current_span("rerank"):
                rrf_results = (await self._rerank(reranker, query, rrf_results))[:top_k]

        return Retrieval(
            chunks=rrf_results,
            # Vector candidates come nearest first.
            best_similarity=(
                _cosine_similarity(query_vector, [float(x) for x in vector_candidates[0].embedding])
                if vector_candidates
                else -1.0
            ),
            keyword_match=bool(keyword_candidates),
        )

    @staticmethod
    async def _rerank(
        reranker: CrossEncoderReranker, query: str, fused: list[tuple[DocumentChunk, float]]
    ) -> list[tuple[DocumentChunk, float]]:
        try:
            scores = await reranker.scores(query, [chunk.content for chunk, _ in fused])
        except Exception:
            # An optional improvement must not take search down with it.
            logger.exception("Reranking failed; keeping the fused order")
            return fused
        order = sorted(range(len(fused)), key=lambda i: scores[i], reverse=True)
        return [fused[i] for i in order]

    async def _vector_search(
        self, query_vector: list[float], tenant_id: uuid.UUID, limit: int
    ) -> list[DocumentChunk]:
        """Dense similarity search using pgvector cosine distance."""
        # The HNSW index returns the nearest chunks of ANY tenant (ef_search of
        # them) and the tenant filter runs afterwards, which can leave fewer
        # than `limit`, even zero. Iterative scans keep going until enough
        # rows pass the filter. Needs pgvector 0.8+; lasts for this transaction.
        await self.db.execute(select(func.set_config("hnsw.iterative_scan", "strict_order", True)))

        distance = DocumentChunk.embedding.cosine_distance(query_vector)
        nearest = select(DocumentChunk).where(DocumentChunk.tenant_id == tenant_id).limit(limit)
        chunks = list((await self.db.execute(nearest.order_by(distance))).scalars().all())
        if len(chunks) < limit:
            # Either the tenant has fewer chunks than that (so this is cheap),
            # or the scan hit its limit or couldn't reach them in the graph.
            # "+ 0" stops Postgres using the vector index: an exact search.
            exact = nearest.order_by(distance + 0)
            chunks = list((await self.db.execute(exact)).scalars().all())
        return chunks

    async def _keyword_search(
        self, query_text: str, tenant_id: uuid.UUID, limit: int
    ) -> list[DocumentChunk]:
        """Sparse text search with websearch_to_tsquery on the stored search_vector."""
        result = await self.db.execute(self._keyword_statement(query_text, tenant_id, limit))
        return list(result.scalars().all())

    @staticmethod
    def _keyword_statement(
        query_text: str, tenant_id: uuid.UUID, limit: int
    ) -> Select[tuple[DocumentChunk]]:
        ts_query = func.websearch_to_tsquery("english", query_text)
        # The stored, generated column. Calling to_tsvector() here would re-parse
        # every chunk the tenant owns, on every search.
        document = DocumentChunk.search_vector
        return (
            select(DocumentChunk)
            .where(DocumentChunk.tenant_id == tenant_id, document.op("@@")(ts_query))
            .order_by(func.ts_rank_cd(document, ts_query).desc())
            .limit(limit)
        )

    def _apply_rrf(
        self, vector_results: list[DocumentChunk], keyword_results: list[DocumentChunk], top_k: int
    ) -> list[tuple[DocumentChunk, float]]:
        """Calculates Reciprocal Rank Fusion (RRF) scores and sorts chunks."""

        scores: dict[uuid.UUID, float] = {}
        chunk_map: dict[uuid.UUID, DocumentChunk] = {}

        for rank, chunk in enumerate(vector_results, start=1):
            chunk_map[chunk.id] = chunk
            scores[chunk.id] = scores.get(chunk.id, 0.0) + (1.0 / (self.rrf_k + rank))

        for rank, chunk in enumerate(keyword_results, start=1):
            chunk_map[chunk.id] = chunk
            scores[chunk.id] = scores.get(chunk.id, 0.0) + (1.0 / (self.rrf_k + rank))

        sorted_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)[:top_k]

        return [(chunk_map[cid], scores[cid]) for cid in sorted_ids]


def get_search_service(
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    embedder: Annotated[BaseEmbeddingService, Depends(get_embedding_service)],
) -> HybridSearchService:
    return HybridSearchService(db=db, embedding_service=embedder)
