import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_embedding_service, get_tenant_db
from app.models.document import DocumentChunk
from app.services.embedding import BaseEmbeddingService


class HybridSearchService:
    """
    Executes hybrid retrieval combining dense vector similarity (pgvector)
    and sparse keyword search (TSVector) with Reciprocal Rank Fusion (RRF).
    """

    def __init__(self, db: AsyncSession, embedding_service: BaseEmbeddingService, rrf_k: int = 60):
        self.db = db
        self.embedding_service = embedding_service
        self.rrf_k = rrf_k

    async def search(
        self, query: str, tenant_id: uuid.UUID, top_k: int = 5, vector_weight: float = 0.5
    ) -> list[tuple[DocumentChunk, float]]:
        if not query.strip():
            return []

        query_vector = await self.embedding_service.generate_single_embedding(query)

        vector_candidates = await self._vector_search(
            query_vector=query_vector, tenant_id=tenant_id, limit=top_k * 3
        )

        keyword_candidates = await self._keyword_search(
            query_text=query, tenant_id=tenant_id, limit=top_k * 3
        )

        rrf_results = self._apply_rrf(
            vector_results=vector_candidates, keyword_results=keyword_candidates, top_k=top_k
        )

        return rrf_results

    async def _vector_search(
        self, query_vector: list[float], tenant_id: uuid.UUID, limit: int
    ) -> list[DocumentChunk]:
        """Dense similarity search using pgvector cosine distance."""

        stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.tenant_id == tenant_id)
            .order_by(DocumentChunk.embedding.cosine_distance(query_vector))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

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
