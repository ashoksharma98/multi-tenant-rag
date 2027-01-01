"""Small helpers shared by the v1 endpoint modules."""

import json
from collections.abc import Iterable
from typing import Any

from app.models.document import DocumentChunk
from app.schemas.search import CitationResponse, SearchResultChunk
from app.services.citations import CitedAnswer


def chunks_to_results(
    chunks: Iterable[tuple[DocumentChunk, float]],
) -> list[SearchResultChunk]:
    return [
        SearchResultChunk(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            content=chunk.content,
            chunk_index=chunk.chunk_index,
            page_number=chunk.page_number,
            section=chunk.section,
            score=score,
        )
        for chunk, score in chunks
    ]


def citations_to_response(answer: CitedAnswer) -> list[CitationResponse]:
    return [CitationResponse.model_validate(citation) for citation in answer.citations]


def sse_event(event: str, data: Any) -> str:
    """One Server-Sent Event frame. `data` is JSON-encoded onto a single line."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
