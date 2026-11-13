import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field

from app.models.chat import MessageRole
from app.schemas.search import SearchResultChunk


class CreateSessionRequest(BaseModel):
    title: Optional[str] = Field("New Conversation", max_length=255)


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
    messages: List[ChatMessageResponse] = []


class ChatMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000, description="User query message")
    top_k: int = Field(5, ge=1, le=10, description="Top context chunks to retrieve")


class ChatMessageResultResponse(BaseModel):
    session_id: uuid.UUID
    user_message: str
    assistant_response: str
    sources: List[SearchResultChunk]
