import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from fastapi import HTTPException, status
from groq import AsyncGroq
from openai import AsyncAzureOpenAI
from opentelemetry.trace import Status, StatusCode

from app.core.circuit_breaker import CircuitBreaker
from app.core.config import settings
from app.core.tracing import tracer

logger = logging.getLogger(__name__)


@dataclass
class LLMCall:
    """Filled in while answering: with failover, only then is the model known."""

    model: str | None = None


class BaseLLMService(ABC):
    """Abstract interface for LLM response generation and streaming."""

    model = "unknown"

    @abstractmethod
    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        """Generates a complete non-streamed response."""
        pass

    # Not `async def`: implementations are async generators, so calling one
    # returns the iterator directly rather than a coroutine.
    @abstractmethod
    def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        """Yields response tokens asynchronously as they are generated."""
        pass


class GroqLLMService(BaseLLMService):
    """LLM provider using Groq API (e.g. llama-3.3-70b-versatile)."""

    def __init__(self):
        self.client = AsyncGroq(
            api_key=settings.GROQ_API_KEY,
            timeout=settings.LLM_PROVIDER_TIMEOUT_SECONDS,
        )
        self.model = settings.GROQ_MODEL

    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return response.choices[0].message.content or ""

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            stream=True,
        )
        async for chunk in stream:
            content = chunk.choices[0].delta.content
            if content:
                yield content


class AzureOpenAILLMService(BaseLLMService):
    """LLM provider using Azure OpenAI (e.g. gpt-4o-mini)."""

    def __init__(self):
        self.client = AsyncAzureOpenAI(
            api_key=settings.OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.OPENAI_API_VERSION,
            timeout=settings.LLM_PROVIDER_TIMEOUT_SECONDS,
        )
        self.model = settings.OPENAI_DEPLOYMENT_ID

    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
        )
        return response.choices[0].message.content or ""

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class FailoverLLMService(BaseLLMService):
    """
    Wraps multiple BaseLLMService providers and automatically routes each
    request to the next one if the current provider errors out or times out
    (e.g. "GroqLLMService" down -> fails over to "AzureOpenAILLMService").
    Providers are tried in the given order; a circuit breaker skips a
    provider that's recently failed repeatedly, so a sustained outage costs
    one timeout per provider total (while the breaker is warming up), not one
    per request.

    Streaming is only failed over *before the first token* -- once a token
    has reached the caller (and likely the client), silently restarting on a
    different provider would splice together two independent completions.
    A failure after that point is recorded for the breaker and re-raised.
    """

    def __init__(self, providers: list[tuple[str, BaseLLMService]], breaker: CircuitBreaker):
        if not providers:
            raise ValueError("FailoverLLMService requires at least one provider.")
        self.providers = providers
        self.breaker = breaker

    async def _ordered_providers(self) -> list[tuple[str, BaseLLMService]]:
        healthy: list[tuple[str, BaseLLMService]] = []
        tripped: list[tuple[str, BaseLLMService]] = []
        for name, provider in self.providers:
            (tripped if await self.breaker.is_open(name) else healthy).append((name, provider))
        # Providers whose circuit is open go last, not excluded entirely --
        # if every provider looks down, attempting one anyway (at the cost of
        # one timeout) beats refusing the request outright on a breaker state
        # that might be stale.
        return healthy + tripped

    async def generate_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> str:
        last_exc: Exception | None = None
        for name, provider in await self._ordered_providers():
            try:
                with tracer.start_as_current_span(
                    "llm", attributes={"llm.provider": name, "llm.model": provider.model}
                ):
                    result = await provider.generate_response(messages, temperature)
            except Exception as e:
                logger.warning("LLM provider %r failed (%s); failing over.", name, e)
                await self.breaker.record_failure(name)
                last_exc = e
                continue
            await self.breaker.record_success(name)
            if call is not None:
                call.model = provider.model
            return result

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="All LLM providers are currently unavailable.",
        ) from last_exc

    async def stream_response(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        call: LLMCall | None = None,
    ) -> AsyncGenerator[str, None]:
        last_exc: Exception | None = None
        for name, provider in await self._ordered_providers():
            upstream = provider.stream_response(messages, temperature)
            # Ended by hand, not `with`: a generator may be resumed and closed in
            # different contexts, which a "current" span doesn't survive.
            span = tracer.start_span(
                "llm",
                attributes={"llm.provider": name, "llm.model": provider.model, "llm.stream": True},
            )
            try:
                first_chunk = await upstream.__anext__()
            except StopAsyncIteration:
                span.end()
                await self.breaker.record_success(name)
                return
            except Exception as e:
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR))
                span.end()
                logger.warning(
                    "LLM provider %r failed before first token (%s); failing over.", name, e
                )
                await self.breaker.record_failure(name)
                last_exc = e
                continue

            await self.breaker.record_success(name)
            span.add_event("first token")
            if call is not None:
                call.model = provider.model
            try:
                yield first_chunk
                async for chunk in upstream:
                    yield chunk
            except Exception as e:
                # Already streaming to the caller -- can't silently switch
                # providers mid-response. Just mark it unhealthy and surface
                # the error as-is.
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR))
                logger.warning("LLM provider %r failed mid-stream (%s).", name, e)
                await self.breaker.record_failure(name)
                raise
            finally:
                span.end()
            return

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="All LLM providers are currently unavailable.",
        ) from last_exc
