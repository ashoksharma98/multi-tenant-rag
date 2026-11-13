import uuid
from typing import Annotated, Dict, List, Tuple

from fastapi import Depends
from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_embedding_service, get_tenant_db
from app.models.document import DocumentChunk
from app.services.embedding import BaseEmbeddingService


class HybridSearchService:
    """
    Executes hybrid retrieval combining dense vector similarity (pgvector)
    and sparse keyword search (TSVector) with Reciprocal Rank Fusion (RRF).
    """

    def __init__(
        self,
        db: AsyncSession,
        embedding_service: BaseEmbeddingService,
        rrf_k: int = 60
    ):
        self.db = db
        self.embedding_service = embedding_service
        self.rrf_k = rrf_k

    async def search(
        self,
        query: str,
        tenant_id: uuid.UUID,
        top_k: int = 5,
        vector_weight: float = 0.5
    ) -> List[Tuple[DocumentChunk, float]]:
        if not query.strip():
            return []

        query_vector = await self.embedding_service.generate_single_embedding(query)

        vector_candidates = await self._vector_search(
            query_vector=query_vector,
            tenant_id=tenant_id,
            limit=top_k * 3
        )

        keyword_candidates = await self._keyword_search(
            query_text=query,
            tenant_id=tenant_id,
            limit=top_k * 3
        )

        rrf_results = self._apply_rrf(
            vector_results=vector_candidates,
            keyword_results=keyword_candidates,
            top_k=top_k
        )

        return rrf_results

    async def _vector_search(
        self,
        query_vector: List[float],
        tenant_id: uuid.UUID,
        limit: int
    ) -> List[DocumentChunk]:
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
        self,
        query_text: str,
        tenant_id: uuid.UUID,
        limit: int
    ) -> List[DocumentChunk]:
        """Sparse text search using PostgreSQL websearch_to_tsquery on content."""

        ts_query = func.websearch_to_tsquery("english", query_text)

        stmt = (
            select(DocumentChunk)
            .where(
                DocumentChunk.tenant_id == tenant_id,
                func.to_tsvector("english", DocumentChunk.content).op("@@")(ts_query),
            )
            .order_by(
                func.ts_rank_cd(
                    func.to_tsvector("english", DocumentChunk.content),
                    ts_query,
                ).desc()
            )
            .limit(limit)
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    def _apply_rrf(
        self,
        vector_results: List[DocumentChunk],
        keyword_results: List[DocumentChunk],
        top_k: int
    ) -> List[Tuple[DocumentChunk, float]]:
        """Calculates Reciprocal Rank Fusion (RRF) scores and sorts chunks."""

        scores: Dict[uuid.UUID, float] = {}
        chunk_map: Dict[uuid.UUID, DocumentChunk] = {}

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
