from abc import ABC, abstractmethod
from typing import List

from openai import AsyncAzureOpenAI

from app.core.config import settings


class BaseEmbeddingService(ABC):
    """Abstract interface for all vector embedding providers."""

    @abstractmethod
    async def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generates dense vector embeddings for a batch of text strings."""
        pass

    @abstractmethod
    async def generate_single_embedding(self, text: str) -> List[float]:
        """Generates a single dense vector embedding for query/document text."""
        pass


class AzureEmbeddingService:
    """Async Embedding service using Azure OpenAI text-embedding-3-small."""

    def __init__(self):
        self.client = AsyncAzureOpenAI(
            api_key=settings.OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.OPENAI_API_VERSION
        )
        self.deployment_name = settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT

    async def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generates dense vector embeddings for a batch of text strings."""
        if not texts:
            return []

        cleaned_texts = [text.replace("\n", " ") for text in texts]

        response = await self.client.embeddings.create(
            input=cleaned_texts,
            model=self.deployment_name,
        )

        return [data.embedding for data in response.data]

    async def generate_single_embedding(self, text: str) -> List[float]:
        """Generates a single dense vector embedding for query retrieval."""
        results = await self.generate_embeddings([text])
        return results[0]
