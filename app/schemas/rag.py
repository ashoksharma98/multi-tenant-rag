from pydantic import BaseModel, Field

from app.schemas.search import CitationResponse, SearchResultChunk


class RAGQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000, description="User question or prompt")
    top_k: int = Field(5, ge=1, le=10, description="Top contexts to retrieve")
    stream: bool = Field(False, description="Whether to stream response tokens")


class RAGQueryResponse(BaseModel):
    query: str
    answer: str
    sources: list[SearchResultChunk]
    citations: list[CitationResponse]
    # Chunk numbers the model cited that were not retrieved; removed from the answer.
    invalid_citations: list[int]
    # True if retrieval was too weak to answer from, so the LLM was not called.
    refused: bool
