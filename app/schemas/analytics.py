import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class UsageLogResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    endpoint: str
    query_text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    credits_charged: int
    latency_ms: float
    chunks_retrieved: int
    created_at: datetime

    class Config:
        from_attributes = True


class TenantUsageSummary(BaseModel):
    tenant_id: uuid.UUID
    total_queries: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens_consumed: int
    total_credits_charged: int
    avg_latency_ms: float
