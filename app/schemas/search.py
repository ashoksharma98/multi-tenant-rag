import uuid

from pydantic import BaseModel, ConfigDict, Field


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, description="Search query string")
    top_k: int = Field(5, ge=1, le=20, description="Number of results to return")


class SearchResultChunk(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    chunk_index: int
    page_number: int | None = None  # PDFs only
    section: str | None = None  # Markdown only: the nearest heading above
    score: float


class CitationResponse(BaseModel):
    """A [Chunk N] reference in the answer, checked against the retrieved chunks."""

    number: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    page_number: int | None
    section: str | None
    quote: str

    model_config = ConfigDict(from_attributes=True)


class SearchResponse(BaseModel):
    query: str
    total_results: int
    results: list[SearchResultChunk]
