import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.api.dependencies import get_current_tenant_id, get_current_user
from app.core.config import settings
from app.core.redis_client import get_redis
from app.models.user import User

logger = logging.getLogger(__name__)

# Atomic "increment, and set an expiry only on creation" fixed-window counter.
# Redis executes scripts single-threaded/atomically, so this never races the way
# a separate INCR + EXPIRE pair could (e.g. a crash between the two calls leaving
# a key that lives forever). ARGV[1] is the window length in milliseconds.
_INCR_WITH_EXPIRY_SCRIPT = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("PEXPIRE", KEYS[1], ARGV[1])
end
return current
"""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiter:
    """Redis-backed fixed-window rate limiter, shared across every app instance."""

    def __init__(self, redis: Redis):
        self._redis = redis
        self._script = redis.register_script(_INCR_WITH_EXPIRY_SCRIPT)

    async def check(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        full_key = f"ratelimit:{key}"
        current = await self._script(keys=[full_key], args=[window_seconds * 1000])

        if current <= limit:
            return RateLimitResult(True, limit, limit - current, 0)

        ttl_ms = await self._redis.pttl(full_key)
        retry_after = max(ttl_ms, 0) // 1000 + 1
        return RateLimitResult(False, limit, 0, retry_after)


def get_client_ip(request: Request) -> str:
    """
    The real peer IP by default. X-Forwarded-For is only trusted when
    TRUST_PROXY_HEADERS is on -- otherwise any client could set that header
    themselves to get a fresh rate-limit bucket on every request.
    """
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(redis: Redis, key: str, limit: int, window_seconds: int) -> None:
    """
    Checks the limit and raises 429 if exceeded. Fails OPEN (lets the request
    through) if Redis itself is unreachable -- a rate limiter is a defense
    against abuse, not a security boundary, so a transient Redis outage
    should degrade availability gracefully rather than take the whole API down.
    """
    try:
        result = await RateLimiter(redis).check(key, limit, window_seconds)
    except RedisError:
        logger.warning("Rate limiter backend unavailable; failing open for key=%s", key)
        return

    if not result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please slow down and try again shortly.",
            headers={"Retry-After": str(result.retry_after_seconds)},
        )


def rate_limit_by_ip(
    bucket: str, limit: int, window_seconds: int
) -> Callable[..., Awaitable[None]]:
    """Dependency factory: limits requests per client IP, for unauthenticated routes."""

    async def _dependency(
        request: Request,
        redis: Annotated[Redis, Depends(get_redis)],
    ) -> None:
        await enforce_rate_limit(
            redis, f"{bucket}:ip:{get_client_ip(request)}", limit, window_seconds
        )

    return _dependency


def rate_limit_by_tenant(
    bucket: str, limit: int, window_seconds: int
) -> Callable[..., Awaitable[None]]:
    """Dependency factory: limits requests per tenant, for authenticated routes."""

    async def _dependency(
        tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
        redis: Annotated[Redis, Depends(get_redis)],
    ) -> None:
        await enforce_rate_limit(redis, f"{bucket}:tenant:{tenant_id}", limit, window_seconds)

    return _dependency


def rate_limit_by_user(
    bucket: str, limit: int, window_seconds: int
) -> Callable[..., Awaitable[None]]:
    """Dependency factory: limits requests per user, for authenticated routes."""

    async def _dependency(
        current_user: Annotated[User, Depends(get_current_user)],
        redis: Annotated[Redis, Depends(get_redis)],
    ) -> None:
        await enforce_rate_limit(redis, f"{bucket}:user:{current_user.id}", limit, window_seconds)

    return _dependency


def ai_usage_rate_limit_dependencies() -> list[Any]:
    """
    Shared budget for every AI-costly endpoint (upload/search/rag/chat): one
    tenant-wide cap plus a tighter per-user cap inside it, so a single noisy
    user can't burn through their whole tenant's budget alone. Request-count
    based for now -- real cost-weighted metering is the credit system, next up.
    """
    return [
        Depends(
            rate_limit_by_tenant(
                "ai_usage",
                settings.RATE_LIMIT_AI_PER_TENANT,
                settings.RATE_LIMIT_AI_PER_TENANT_WINDOW_SECONDS,
            )
        ),
        Depends(
            rate_limit_by_user(
                "ai_usage",
                settings.RATE_LIMIT_AI_PER_USER,
                settings.RATE_LIMIT_AI_PER_USER_WINDOW_SECONDS,
            )
        ),
    ]
