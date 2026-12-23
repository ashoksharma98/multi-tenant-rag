import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field

from app.models.document import DocumentStatus


def format_page_ranges(pages: list[int]) -> str:
    """[3, 7, 8, 9] -> "3, 7-9"."""
    ranges: list[list[int]] = []
    for page in sorted(pages):
        if ranges and page == ranges[-1][1] + 1:
            ranges[-1][1] = page
        else:
            ranges.append([page, page])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)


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
    skipped_pages: list[int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def warning(self) -> str | None:
        if not self.skipped_pages:
            return None
        one = len(self.skipped_pages) == 1
        return (
            f"{'Page' if one else 'Pages'} {format_page_ranges(self.skipped_pages)} had little or "
            f"no extractable text and {'was' if one else 'were'} not indexed."
        )


class DocumentDetailResponse(DocumentResponse):
    chunks: list[DocumentChunkResponse] = []


class DocumentUploadResponse(DocumentResponse):
    # True if this exact content already existed for the tenant -- no new
    # processing was queued and no credits were charged for this request.
    is_duplicate: bool = False
