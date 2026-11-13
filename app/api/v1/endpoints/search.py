import time
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_user
from app.api.v1.common import chunks_to_results
from app.core.rate_limit import ai_usage_rate_limit_dependencies
from app.core.tokens import count_text_tokens
from app.models.user import User
from app.schemas.search import SearchRequest, SearchResponse
from app.services.credits import CreditService, get_credit_service, require_credits
from app.services.retrieval import HybridSearchService, get_search_service

router = APIRouter(prefix="/search", tags=["search"])


@router.post(
    "",
    response_model=SearchResponse,
    dependencies=[*ai_usage_rate_limit_dependencies(), Depends(require_credits)],
)
async def search(
    payload: SearchRequest,
    user: Annotated[User, Depends(get_current_user)],
    search_service: Annotated[HybridSearchService, Depends(get_search_service)],
    credits: Annotated[CreditService, Depends(get_credit_service)],
) -> SearchResponse:
    """Raw hybrid (vector + full-text, RRF-fused) search over the caller's tenant chunks."""
    start = time.perf_counter()
    chunks = await search_service.search(
        query=payload.query, tenant_id=user.tenant_id, top_k=payload.top_k
    )
    latency_ms = (time.perf_counter() - start) * 1000

    await credits.charge(
        tenant_id=user.tenant_id,
        user_id=user.id,
        endpoint="search",
        query_text=payload.query,
        prompt_tokens=0,
        completion_tokens=0,
        embedding_tokens=count_text_tokens(payload.query),
        chunks_retrieved=len(chunks),
        latency_ms=latency_ms,
    )

    results = chunks_to_results(chunks)
    return SearchResponse(query=payload.query, total_results=len(results), results=results)
