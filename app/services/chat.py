import time
import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_tenant_db
from app.core.tokens import count_text_tokens
from app.models.chat import DEFAULT_TITLE, ChatMessage, ChatSession, MessageRole
from app.services.citations import CitedAnswer, resolve_citations, strip_citations
from app.services.credits import CreditService
from app.services.embedding import BaseEmbeddingService
from app.services.llm import BaseLLMService
from app.services.rag import RAGResult, RAGService

_MAX_TITLE = 60


def title_from_question(question: str) -> str:
    """The question on one line, cut at a word if it is long."""
    title = " ".join(question.split())
    if len(title) > _MAX_TITLE:
        title = title[: _MAX_TITLE - 1].rsplit(" ", 1)[0] + "…"
    return title or DEFAULT_TITLE


class ChatService:
    """Owns chat session CRUD and the grounded-reply orchestration behind
    POST /chat/sessions/{id}/messages."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_session(self, tenant_id: uuid.UUID, title: str | None) -> ChatSession:
        session = ChatSession(title=title or DEFAULT_TITLE, tenant_id=tenant_id)
        self.db.add(session)
        await self.db.commit()
        await self.db.refresh(session)
        return session

    async def list_sessions(self, tenant_id: uuid.UUID) -> list[ChatSession]:
        query = (
            select(ChatSession)
            .where(ChatSession.tenant_id == tenant_id)
            .order_by(ChatSession.updated_at.desc())
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_session_with_messages(
        self, tenant_id: uuid.UUID, session_id: uuid.UUID
    ) -> ChatSession:
        query = (
            select(ChatSession)
            .options(selectinload(ChatSession.messages))
            .where(ChatSession.id == session_id, ChatSession.tenant_id == tenant_id)
        )
        result = await self.db.execute(query)
        session = result.scalar_one_or_none()
        if not session:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat session not found.")
        return session

    async def delete_session(self, tenant_id: uuid.UUID, session_id: uuid.UUID) -> None:
        session = await self._get_session(tenant_id, session_id)
        await self.db.delete(session)
        await self.db.commit()

    async def _get_session(self, tenant_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
        query = select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.tenant_id == tenant_id
        )
        result = await self.db.execute(query)
        session = result.scalar_one_or_none()
        if not session:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat session not found.")
        return session

    async def send_message(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        message: str,
        top_k: int,
        embedder: BaseEmbeddingService,
        llm: BaseLLMService,
    ) -> tuple[CitedAnswer, RAGResult]:
        """
        Verifies the session, runs grounded RAG over the full conversation
        history, persists both the user and assistant messages, charges the
        tenant for the real usage, and returns the checked answer and the RAG result.
        """
        await self._get_session(tenant_id, session_id)

        msg_query = (
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
        msg_res = await self.db.execute(msg_query)
        chat_history = [
            {"role": msg.role.value, "content": strip_citations(msg.content)}
            for msg in msg_res.scalars().all()
        ]

        rag_service = RAGService(db=self.db, embedding_service=embedder, llm_service=llm)
        start = time.perf_counter()
        result = await rag_service.answer_query(
            query=message,
            tenant_id=tenant_id,
            top_k=top_k,
            chat_history=chat_history,
        )
        answer = "".join([token async for token in result.tokens])
        latency_ms = (time.perf_counter() - start) * 1000
        cited = resolve_citations(answer, [chunk for chunk, _ in result.chunks])

        self.db.add_all(
            [
                ChatMessage(
                    session_id=session_id,
                    tenant_id=tenant_id,
                    role=MessageRole.USER,
                    content=message,
                ),
                ChatMessage(
                    session_id=session_id,
                    tenant_id=tenant_id,
                    role=MessageRole.ASSISTANT,
                    content=cited.text,
                ),
            ]
        )
        # Name the chat after its first question, unless it was given a title.
        await self.db.execute(
            update(ChatSession)
            .where(
                ChatSession.id == session_id,
                ChatSession.tenant_id == tenant_id,
                ChatSession.title == DEFAULT_TITLE,
            )
            .values(
                title=title_from_question(chat_history[0]["content"] if chat_history else message)
            )
        )
        await self.db.commit()

        await CreditService(self.db).charge(
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint="chat.message",
            query_text=message,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens(answer),
            embedding_tokens=count_text_tokens(message),
            chunks_retrieved=len(result.chunks),
            latency_ms=latency_ms,
            llm_model=result.call.model,
        )

        return cited, result


def get_chat_service(db: Annotated[AsyncSession, Depends(get_tenant_db)]) -> ChatService:
    return ChatService(db)
