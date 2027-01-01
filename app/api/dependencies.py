import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.circuit_breaker import CircuitBreaker
from app.core.config import settings
from app.core.logging import bind
from app.core.rate_limit import enforce_rate_limit
from app.core.redis_client import get_redis
from app.core.security import decode_access_token
from app.db.session import get_async_db
from app.db.tenant_context import set_tenant
from app.models.tenant import Tenant
from app.models.user import User, UserRole
from app.services.embedding import AzureEmbeddingService, BaseEmbeddingService
from app.services.llm import (
    AzureOpenAILLMService,
    BaseLLMService,
    FailoverLLMService,
    GroqLLMService,
)

_llm_service: BaseLLMService | None = None

bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class TokenPayload:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str


async def get_token_payload(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> TokenPayload:
    """Decodes and validates the bearer access token from the Authorization header."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token.",
            headers=_UNAUTHORIZED_HEADERS,
        )

    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from None
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from None

    try:
        return TokenPayload(
            user_id=uuid.UUID(payload["sub"]),
            tenant_id=uuid.UUID(payload["tenant_id"]),
            role=payload["role"],
        )
    except (KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed access token.",
            headers=_UNAUTHORIZED_HEADERS,
        ) from None


async def _limit_tenant_requests(
    token: Annotated[TokenPayload, Depends(get_token_payload)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> None:
    """A ceiling on all of a tenant's requests, so that no tenant can crowd out the others."""
    await enforce_rate_limit(
        redis,
        f"api:tenant:{token.tenant_id}",
        settings.RATE_LIMIT_API_PER_TENANT,
        settings.RATE_LIMIT_API_PER_TENANT_WINDOW_SECONDS,
    )


@dataclass(frozen=True)
class _AuthContext:
    user: User
    tenant: Tenant


async def _load_auth_context(
    token: Annotated[TokenPayload, Depends(get_token_payload)],
    _limit: Annotated[None, Depends(_limit_tenant_requests)],  # before any query is made
    db: Annotated[AsyncSession, Depends(get_async_db)],
) -> _AuthContext:
    """
    Loads the user and tenant named by the JWT in ONE round trip (a join),
    re-verifying both are still active rather than trusting stale JWT claims.

    get_current_user, get_current_tenant_id, and get_tenant_db each used to
    run their own separate query -- fine locally, but with a remote DB where
    a single round trip costs several hundred ms, paying that twice (or three
    times) per request adds up fast. FastAPI caches a dependency's result per
    request, so no matter how many of those three an endpoint declares, this
    query runs exactly once.
    """
    # From the signed JWT, never from client input. Every later query on this
    # request's session is confined to this tenant by row-level security.
    await set_tenant(db, token.tenant_id)
    bind(tenant_id=str(token.tenant_id), user_id=str(token.user_id))

    query = (
        select(User, Tenant)
        .join(Tenant, Tenant.id == User.tenant_id)
        .where(User.id == token.user_id, Tenant.id == token.tenant_id)
    )
    row = (await db.execute(query)).first()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists or is inactive.",
            headers=_UNAUTHORIZED_HEADERS,
        )

    user, tenant = row
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists or is inactive.",
            headers=_UNAUTHORIZED_HEADERS,
        )
    if not tenant.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant account is inactive, invalid, or does not exist.",
        )
    return _AuthContext(user=user, tenant=tenant)


async def get_current_tenant_id(
    ctx: Annotated[_AuthContext, Depends(_load_auth_context)],
) -> uuid.UUID:
    """Tenant id trusted from a verified JWT claim (not a client-supplied header)."""
    return ctx.tenant.id


async def get_current_user(
    ctx: Annotated[_AuthContext, Depends(_load_auth_context)],
) -> User:
    """The authenticated user, re-checked (via `_load_auth_context`) that it's still active and in-tenant."""
    return ctx.user


def require_roles(*roles: str) -> Callable[..., Awaitable[TokenPayload]]:
    """Dependency factory restricting a route to the given token roles (e.g. 'admin')."""

    async def _checker(
        token: Annotated[TokenPayload, Depends(get_token_payload)],
    ) -> TokenPayload:
        if token.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return token

    return _checker


async def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """
    Restricts a route to tenant admins, judged by the role currently stored in
    the database (not the JWT claim, which stays stale until the access token
    expires after a demotion).
    """
    if user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action.",
        )
    return user


async def get_tenant_db(
    _ctx: Annotated[_AuthContext, Depends(_load_auth_context)],
    db: Annotated[AsyncSession, Depends(get_async_db)],
) -> AsyncGenerator[AsyncSession, None]:
    """
    Database dependency for tenant-scoped routes. Tenant existence/active
    status is already verified by `_load_auth_context`, which also scoped this
    same (per-request cached) session to the tenant for row-level security.
    """
    yield db


_azure_embedding_service: AzureEmbeddingService | None = None


def get_embedding_service() -> BaseEmbeddingService:
    """Dependency provider that yields the active BaseEmbeddingService implementation."""
    global _azure_embedding_service

    if settings.OPENAI_API_KEY and settings.AZURE_OPENAI_ENDPOINT:
        if _azure_embedding_service is None:
            _azure_embedding_service = AzureEmbeddingService()
        return _azure_embedding_service

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="No embedding provider is configured.",
    )


def get_llm_service() -> BaseLLMService:
    """
    Dependency provider yielding the active BaseLLMService instance.

    LLM_PROVIDER picks which configured provider is tried first; if a second
    provider is also configured, requests automatically fail over to it when
    the first one errors out or times out (see FailoverLLMService) -- so chat
    and RAG generation keep working through a single provider outage without
    any code change, as long as both are configured.
    """
    global _llm_service

    if _llm_service is None:
        primary = settings.LLM_PROVIDER.lower()
        factories: dict[str, Callable[[], BaseLLMService | None]] = {
            "groq": lambda: GroqLLMService() if settings.GROQ_API_KEY else None,
            "azure": lambda: AzureOpenAILLMService() if settings.OPENAI_API_KEY else None,
        }
        order = [primary] + [name for name in factories if name != primary]

        candidates: list[tuple[str, BaseLLMService]] = []
        for name in order:
            instance = factories[name]()
            if instance is not None:
                candidates.append((name, instance))

        if not candidates:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="No LLM provider is configured.",
            )

        if len(candidates) == 1:
            _llm_service = candidates[0][1]
        else:
            breaker = CircuitBreaker(
                get_redis(),
                failure_threshold=settings.LLM_CIRCUIT_FAILURE_THRESHOLD,
                cooldown_seconds=settings.LLM_CIRCUIT_COOLDOWN_SECONDS,
                key_prefix="circuit:llm",
            )
            _llm_service = FailoverLLMService(candidates, breaker)

    return _llm_service
