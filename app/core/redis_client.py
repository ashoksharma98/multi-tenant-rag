from redis.asyncio import Redis

from app.core.config import settings

_redis: Redis | None = None


def get_redis() -> Redis:
    """Returns the app-wide singleton Redis client, creating it on first use."""
    global _redis
    if _redis is None:
        _redis = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_RATE_LIMIT_DB,
            # Short timeouts so a Redis outage makes the rate limiter / circuit
            # breaker fail open quickly instead of stalling every request.
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    return _redis


async def dispose_redis() -> None:
    """Closes the singleton Redis client's connection pool. Call on app shutdown."""
    global _redis
    if _redis is not None:
        await _redis.aclose()
    _redis = None
