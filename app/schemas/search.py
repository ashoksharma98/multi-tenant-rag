import uuid
from typing import List, Optional
from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, description="Search query string")
    top_k: int = Field(5, ge=1, le=20, description="Number of results to return")


class SearchResultChunk(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    chunk_index: int
    score: float


class SearchResponse(BaseModel):
    query: str
    total_results: int
    results: List[SearchResultChunk]
