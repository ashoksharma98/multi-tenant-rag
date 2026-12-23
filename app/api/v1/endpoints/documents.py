import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.api.dependencies import get_current_tenant_id, get_current_user, require_admin
from app.core.rate_limit import ai_usage_rate_limit_dependencies
from app.models.user import User
from app.schemas.document import (
    DocumentDetailResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from app.services.credits import require_credits
from app.services.ingestion import DocumentIngestionService, get_document_service

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[*ai_usage_rate_limit_dependencies(), Depends(require_credits)],
)
async def upload_document(
    response: Response,
    file: Annotated[UploadFile, File(description="PDF, TXT or Markdown file")],
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[DocumentIngestionService, Depends(get_document_service)],
) -> DocumentUploadResponse:
    """
    Queue a document for async processing. Returns 202 for new content, or 200
    with `is_duplicate=true` when identical content already exists for the tenant.
    """
    doc, is_duplicate = await service.handle_upload(
        file=file, tenant_id=user.tenant_id, user_id=user.id
    )
    if is_duplicate:
        response.status_code = status.HTTP_200_OK
    result = DocumentUploadResponse.model_validate(doc)
    result.is_duplicate = is_duplicate
    return result


@router.get("", response_model=list[DocumentResponse])
async def list_documents(
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[DocumentIngestionService, Depends(get_document_service)],
) -> list[DocumentResponse]:
    docs = await service.list_for_tenant(tenant_id)
    return [DocumentResponse.model_validate(d) for d in docs]


@router.get("/{document_id}/status", response_model=DocumentResponse)
async def get_document_status(
    document_id: uuid.UUID,
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[DocumentIngestionService, Depends(get_document_service)],
) -> DocumentResponse:
    doc = await service.get_for_tenant(tenant_id, document_id)
    return DocumentResponse.model_validate(doc)


@router.get("/{document_id}", response_model=DocumentDetailResponse)
async def get_document(
    document_id: uuid.UUID,
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[DocumentIngestionService, Depends(get_document_service)],
) -> DocumentDetailResponse:
    doc = await service.get_with_chunks(tenant_id, document_id)
    result = DocumentDetailResponse.model_validate(doc)
    result.chunks.sort(key=lambda c: c.chunk_index)
    return result


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    admin: Annotated[User, Depends(require_admin)],
    service: Annotated[DocumentIngestionService, Depends(get_document_service)],
) -> Response:
    """Admins only: documents are shared by the whole workspace. Credits are not refunded."""
    await service.delete_document(admin.tenant_id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
