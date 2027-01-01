import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.chat import DEFAULT_TITLE, MessageRole
from app.schemas.search import CitationResponse, SearchResultChunk


class CreateSessionRequest(BaseModel):
    title: str | None = Field(DEFAULT_TITLE, max_length=255)


class ChatSessionResponse(BaseModel):
    id: uuid.UUID
    title: str
    tenant_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ChatMessageResponse(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class ChatSessionDetailResponse(ChatSessionResponse):
    messages: list[ChatMessageResponse] = []


class ChatMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000, description="User query message")
    top_k: int = Field(5, ge=1, le=10, description="Top context chunks to retrieve")


class ChatMessageResultResponse(BaseModel):
    session_id: uuid.UUID
    user_message: str
    assistant_response: str
    sources: list[SearchResultChunk]
    citations: list[CitationResponse]
    # Chunk numbers the model cited that were not retrieved; removed from the answer.
    invalid_citations: list[int]
    # True if retrieval was too weak to answer from, so the LLM was not called.
    refused: bool
