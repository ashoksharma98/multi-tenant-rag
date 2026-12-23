"""Small helpers shared by the v1 endpoint modules."""

import json
from collections.abc import Iterable
from typing import Any

from app.models.document import DocumentChunk
from app.schemas.search import SearchResultChunk


def chunks_to_results(
    chunks: Iterable[tuple[DocumentChunk, float]],
) -> list[SearchResultChunk]:
    return [
        SearchResultChunk(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            content=chunk.content,
            chunk_index=chunk.chunk_index,
            score=score,
        )
        for chunk, score in chunks
    ]


def sse_event(event: str, data: Any) -> str:
    """One Server-Sent Event frame. `data` is JSON-encoded onto a single line."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
