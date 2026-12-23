from abc import ABC, abstractmethod

from openai import AsyncAzureOpenAI

from app.core.config import settings

# Azure limits one request to 2,048 texts and 300,000 tokens. A 500-character
# chunk stays under 1,000 tokens even in token-heavy scripts.
_MAX_BATCH = 256


class BaseEmbeddingService(ABC):
    """Abstract interface for all vector embedding providers."""

    @abstractmethod
    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        """Generates dense vector embeddings for a batch of text strings."""
        pass

    @abstractmethod
    async def generate_single_embedding(self, text: str) -> list[float]:
        """Generates a single dense vector embedding for query/document text."""
        pass


class AzureEmbeddingService(BaseEmbeddingService):
    """Async Embedding service using Azure OpenAI text-embedding-3-small."""

    def __init__(self):
        self.client = AsyncAzureOpenAI(
            api_key=settings.OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.OPENAI_API_VERSION,
        )
        self.deployment_name = settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT

    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        """Generates dense vector embeddings for a batch of text strings."""
        if not texts:
            return []

        cleaned_texts = [text.replace("\n", " ") for text in texts]

        vectors: list[list[float]] = []
        for start in range(0, len(cleaned_texts), _MAX_BATCH):
            response = await self.client.embeddings.create(
                input=cleaned_texts[start : start + _MAX_BATCH],
                model=self.deployment_name,
            )
            vectors.extend(data.embedding for data in response.data)
        return vectors

    async def generate_single_embedding(self, text: str) -> list[float]:
        """Generates a single dense vector embedding for query retrieval."""
        results = await self.generate_embeddings([text])
        return results[0]
