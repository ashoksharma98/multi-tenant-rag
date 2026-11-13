import uuid
from typing import List, Optional
from pydantic import BaseModel, Field

from app.schemas.search import SearchResultChunk


class RAGQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000, description="User question or prompt")
    top_k: int = Field(5, ge=1, le=10, description="Top contexts to retrieve")
    stream: bool = Field(False, description="Whether to stream response tokens")


class RAGQueryResponse(BaseModel):
    query: str
    answer: str
    sources: List[SearchResultChunk]
