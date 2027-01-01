"""Deterministic stand-ins for the paid external APIs. The database is never faked."""

import hashlib
import math
import re
from collections.abc import AsyncGenerator

from app.services.embedding import BaseEmbeddingService
from app.services.llm import BaseLLMService, LLMCall

EMBEDDING_DIM = 1536


def embed(text: str) -> list[float]:
    """Hashed bag of words: texts sharing words get similar unit vectors."""
    vector = [0.0] * EMBEDDING_DIM
    for word in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(word.encode()).digest()
        vector[int.from_bytes(digest[:4], "big") % EMBEDDING_DIM] += 1.0
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        vector[0] = norm = 1.0
    return [v / norm for v in vector]


class FakeEmbeddingService(BaseEmbeddingService):
    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None

    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return [embed(t) for t in texts]

    async def generate_single_embedding(self, text: str) -> list[float]:
        return (await self.generate_embeddings([text]))[0]


class FakeLLMService(BaseLLMService):
    model = "fake-model"

    def __init__(
        self,
        tokens: tuple[str, ...] = ("Grounded ", "answer ", "[Chunk 1]."),
        fail_after: int | None = None,
    ) -> None:
        self.tokens = tokens
        # Raise once this many tokens have been produced (0 = before the first).
        self.fail_after = fail_after
        self.calls: list[list[dict[str, str]]] = []

    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        self.calls.append(messages)
        if self.fail_after is not None:
            raise RuntimeError("provider down")
        if call is not None:
            call.model = self.model
        return "".join(self.tokens)

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        self.calls.append(messages)
        if call is not None:
            call.model = self.model
        for i, token in enumerate(self.tokens):
            if self.fail_after == i:
                raise RuntimeError("provider down")
            yield token
