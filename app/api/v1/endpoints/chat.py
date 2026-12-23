import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies import (
    get_current_tenant_id,
    get_current_user,
    get_embedding_service,
    get_llm_service,
)
from app.api.v1.common import chunks_to_results, citations_to_response
from app.core.rate_limit import ai_usage_rate_limit_dependencies
from app.models.user import User
from app.schemas.chat import (
    ChatMessageRequest,
    ChatMessageResultResponse,
    ChatSessionDetailResponse,
    ChatSessionResponse,
    CreateSessionRequest,
)
from app.services.chat import ChatService, get_chat_service
from app.services.credits import require_credits
from app.services.embedding import BaseEmbeddingService
from app.services.llm import BaseLLMService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/sessions", response_model=ChatSessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: CreateSessionRequest,
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> ChatSessionResponse:
    session = await service.create_session(tenant_id, payload.title)
    return ChatSessionResponse.model_validate(session)


@router.get("/sessions", response_model=list[ChatSessionResponse])
async def list_sessions(
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> list[ChatSessionResponse]:
    sessions = await service.list_sessions(tenant_id)
    return [ChatSessionResponse.model_validate(s) for s in sessions]


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailResponse)
async def get_session(
    session_id: uuid.UUID,
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> ChatSessionDetailResponse:
    session = await service.get_session_with_messages(tenant_id, session_id)
    return ChatSessionDetailResponse.model_validate(session)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: uuid.UUID,
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> Response:
    await service.delete_session(tenant_id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ChatMessageResultResponse,
    dependencies=[*ai_usage_rate_limit_dependencies(), Depends(require_credits)],
)
async def send_message(
    session_id: uuid.UUID,
    payload: ChatMessageRequest,
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[ChatService, Depends(get_chat_service)],
    embedder: Annotated[BaseEmbeddingService, Depends(get_embedding_service)],
    llm: Annotated[BaseLLMService, Depends(get_llm_service)],
) -> ChatMessageResultResponse:
    """Grounded reply over the full conversation history; both turns are persisted."""
    answer, result = await service.send_message(
        tenant_id=user.tenant_id,
        user_id=user.id,
        session_id=session_id,
        message=payload.message,
        top_k=payload.top_k,
        embedder=embedder,
        llm=llm,
    )
    return ChatMessageResultResponse(
        session_id=session_id,
        user_message=payload.message,
        assistant_response=answer.text,
        sources=chunks_to_results(result.chunks),
        citations=citations_to_response(answer),
        invalid_citations=answer.invalid_citations,
        refused=result.refused,
    )
