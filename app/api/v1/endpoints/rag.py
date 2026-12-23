import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.dependencies import get_current_user
from app.api.v1.common import chunks_to_results, citations_to_response, sse_event
from app.core.rate_limit import ai_usage_rate_limit_dependencies
from app.core.tokens import count_text_tokens
from app.db.session import get_sessionmaker
from app.db.tenant_context import tenant_info
from app.models.user import User
from app.schemas.rag import RAGQueryRequest, RAGQueryResponse
from app.services.citations import resolve_citations
from app.services.credits import CreditService, get_credit_service, require_credits
from app.services.rag import RAGService, get_rag_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rag", tags=["rag"])

_STREAM_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",  # stop nginx-style proxies from buffering the stream
}


@router.post(
    "/chat",
    response_model=RAGQueryResponse,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "SSE stream when stream=true"}
    },
    dependencies=[*ai_usage_rate_limit_dependencies(), Depends(require_credits)],
)
async def rag_chat(
    payload: RAGQueryRequest,
    user: Annotated[User, Depends(get_current_user)],
    rag: Annotated[RAGService, Depends(get_rag_service)],
    credits: Annotated[CreditService, Depends(get_credit_service)],
):
    """
    One-shot grounded Q&A over the tenant's documents. JSON by default; with
    `stream=true` the response is an SSE stream of `sources`, `token`,
    `citations`, `done` (or `error`) events.
    """
    tenant_id, user_id = user.tenant_id, user.id
    start = time.perf_counter()

    if not payload.stream:
        result = await rag.answer_query(
            query=payload.query, tenant_id=tenant_id, top_k=payload.top_k
        )
        answer = "".join([token async for token in result.tokens])
        await credits.charge(
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint="rag.chat",
            query_text=payload.query,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens(answer),
            embedding_tokens=count_text_tokens(payload.query),
            chunks_retrieved=len(result.chunks),
            latency_ms=(time.perf_counter() - start) * 1000,
            llm_model=result.call.model,
        )
        cited = resolve_citations(answer, [chunk for chunk, _ in result.chunks])
        return RAGQueryResponse(
            query=payload.query,
            answer=cited.text,
            sources=chunks_to_results(result.chunks),
            citations=citations_to_response(cited),
            invalid_citations=cited.invalid_citations,
            refused=result.refused,
        )

    result = await rag.answer_query(
        query=payload.query, tenant_id=tenant_id, top_k=payload.top_k, stream=True
    )
    token_stream, chunks = result.tokens, result.chunks
    # Pull the first token before committing to a 200: if every provider is
    # down, the client gets a real 503 rather than a 200 with an error frame.
    first_token = await anext(token_stream, None)
    sources = [s.model_dump(mode="json") for s in chunks_to_results(chunks)]
    prompt_tokens = result.prompt_tokens
    embedding_tokens = count_text_tokens(payload.query)
    query_text = payload.query
    chunk_count = len(chunks)

    async def charge_stream(parts: list[str]) -> None:
        # The request-scoped session is not safe to use once the response has
        # started streaming, so the debit runs on its own short-lived session.
        try:
            async with get_sessionmaker()(info=tenant_info(tenant_id)) as db:
                await CreditService(db).charge(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint="rag.chat.stream",
                    query_text=query_text,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=result.completion_tokens("".join(parts)),
                    embedding_tokens=embedding_tokens,
                    chunks_retrieved=chunk_count,
                    latency_ms=(time.perf_counter() - start) * 1000,
                    llm_model=result.call.model,
                )
        except Exception:
            logger.exception("Failed to record usage for streamed RAG response")

    async def event_stream() -> AsyncGenerator[str, None]:
        parts: list[str] = []
        try:
            yield sse_event("sources", sources)
            if first_token is not None:
                parts.append(first_token)
                yield sse_event("token", {"token": first_token})
                async for token in token_stream:
                    parts.append(token)
                    yield sse_event("token", {"token": token})
            # The text is already on screen, so bad citations are reported here
            # for the client to flag rather than removed.
            cited = resolve_citations("".join(parts), [chunk for chunk, _ in chunks])
            yield sse_event(
                "citations",
                {
                    "citations": [c.model_dump(mode="json") for c in citations_to_response(cited)],
                    "invalid_citations": cited.invalid_citations,
                },
            )
            yield sse_event("done", {"refused": result.refused})
        except Exception:
            logger.exception("RAG stream failed mid-response")
            yield sse_event("error", {"detail": "The response was interrupted. Please try again."})
        finally:
            # Also runs when the client disconnects; shield so cancellation
            # cannot abort the billing write halfway.
            await asyncio.shield(charge_stream(parts))

    return StreamingResponse(
        event_stream(), media_type="text/event-stream", headers=_STREAM_HEADERS
    )
