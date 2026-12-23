import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_embedding_service, get_llm_service, get_tenant_db
from app.core.config import settings
from app.core.tokens import count_message_tokens, count_text_tokens
from app.models.document import DocumentChunk
from app.services.embedding import BaseEmbeddingService
from app.services.llm import BaseLLMService
from app.services.retrieval import HybridSearchService

SYSTEM_PROMPT_TEMPLATE = """You are an enterprise AI assistant answering questions based strictly on the provided context.

### Instructions:
1. Base your answer ONLY on the context blocks provided below.
2. If the context does not contain enough information to answer the question, state: "I cannot answer this based on the provided documents." Do not invent facts.
3. Reference sources using [Chunk X] notation when making specific claims. Cite only chunk numbers that appear below.
4. Keep answers concise, direct, and professionally structured.

### Provided Context:
{context_text}
"""


REFUSAL = "I could not find an answer to this in your documents."


@dataclass(frozen=True)
class RAGResult:
    tokens: AsyncGenerator[str, None]  # the whole answer in one piece unless streaming
    chunks: list[tuple[DocumentChunk, float]]
    messages: list[dict[str, str]]
    refused: bool = False  # retrieval was too weak, so the LLM was not called

    @property
    def prompt_tokens(self) -> int:
        return 0 if self.refused else count_message_tokens(self.messages)

    def completion_tokens(self, answer: str) -> int:
        return 0 if self.refused else count_text_tokens(answer)


async def _once(text: str) -> AsyncGenerator[str, None]:
    yield text


class RAGService:
    """Orchestrates hybrid retrieval, prompt formatting, and LLM answer generation."""

    def __init__(
        self,
        db: AsyncSession,
        embedding_service: BaseEmbeddingService,
        llm_service: BaseLLMService,
    ):
        self.retrieval_service = HybridSearchService(db=db, embedding_service=embedding_service)
        self.llm_service = llm_service

    def build_prompt_messages(
        self,
        query: str,
        retrieved_chunks: list[tuple[DocumentChunk, float]],
        chat_history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        """Formats retrieved chunks into a system context block."""

        context_blocks = []

        for idx, (chunk, _score) in enumerate(retrieved_chunks, start=1):
            page = f" | Page {chunk.page_number}" if chunk.page_number else ""
            block = (
                f"[Chunk {idx}{page} | Document ID: {chunk.document_id} "
                f"| Index: {chunk.chunk_index}]\n"
                f"{chunk.content.strip()}"
            )
            context_blocks.append(block)

        context_text = (
            "\n\n---\n\n".join(context_blocks) if context_blocks else "No relevant context found."
        )
        system_content = SYSTEM_PROMPT_TEMPLATE.format(context_text=context_text)

        messages = [{"role": "system", "content": system_content}]

        if chat_history:
            messages.extend(chat_history)

        messages.append({"role": "user", "content": query})

        return messages

    async def answer_query(
        self,
        query: str,
        tenant_id: uuid.UUID,
        top_k: int = 5,
        stream: bool = False,
        chat_history: list[dict[str, str]] | None = None,
    ) -> RAGResult:
        """
        Executes hybrid retrieval, builds prompt messages with chat history,
        and returns the answer, streamed or complete. When retrieval is too
        weak to answer from, refuses without calling the LLM.
        """
        found = await self.retrieval_service.retrieve(query, tenant_id, top_k)
        # A follow-up such as "and in Norway?" scores low on its own although the
        # conversation gives it meaning, so weak scores only count when nothing
        # has been answered yet.
        answered_before = any(
            m["role"] == "assistant" and m["content"] != REFUSAL for m in chat_history or []
        )
        if not found.chunks or (not answered_before and found.is_weak(settings.RAG_MIN_SIMILARITY)):
            return RAGResult(_once(REFUSAL), [], [], refused=True)

        chunks = found.chunks
        messages = self.build_prompt_messages(query, chunks, chat_history)

        if stream:
            return RAGResult(self.llm_service.stream_response(messages), chunks, messages)
        else:
            answer = await self.llm_service.generate_response(messages)
            return RAGResult(_once(answer), chunks, messages)


def get_rag_service(
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    embedder: Annotated[BaseEmbeddingService, Depends(get_embedding_service)],
    llm: Annotated[BaseLLMService, Depends(get_llm_service)],
) -> RAGService:
    return RAGService(db=db, embedding_service=embedder, llm_service=llm)
