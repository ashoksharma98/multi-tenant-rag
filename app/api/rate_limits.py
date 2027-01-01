"""Rate limits that need to know who is calling."""

from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit
from app.core.redis_client import get_redis
from app.models.user import User


async def limit_ai_usage(
    user: Annotated[User, Depends(get_current_user)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> None:
    """
    One budget for every AI-costly endpoint (upload/search/rag/chat): a cap per
    user, and one for the whole tenant.
    """
    # User first: a request refused here must not count against the tenant, or
    # one user hammering the API would lock out all their colleagues.
    await enforce_rate_limit(
        redis,
        f"ai_usage:user:{user.id}",
        settings.RATE_LIMIT_AI_PER_USER,
        settings.RATE_LIMIT_AI_PER_USER_WINDOW_SECONDS,
    )
    await enforce_rate_limit(
        redis,
        f"ai_usage:tenant:{user.tenant_id}",
        settings.RATE_LIMIT_AI_PER_TENANT,
        settings.RATE_LIMIT_AI_PER_TENANT_WINDOW_SECONDS,
    )
