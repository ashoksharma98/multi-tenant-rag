import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.document import DocumentStatus


class DocumentChunkResponse(BaseModel):
    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    section: str | None
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentResponse(BaseModel):
    id: uuid.UUID
    title: str
    file_type: str
    file_size_bytes: int
    status: DocumentStatus
    tenant_id: uuid.UUID
    error_message: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentDetailResponse(DocumentResponse):
    chunks: list[DocumentChunkResponse] = []


class DocumentUploadResponse(DocumentResponse):
    # True if this exact content already existed for the tenant -- no new
    # processing was queued and no credits were charged for this request.
    is_duplicate: bool = False
