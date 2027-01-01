"""
Counts each tenant's AI requests that are still running, across all processes.

Cost is only known once a request is done, so without this a tenant with one
credit left could start any number of requests at the same moment.
"""

import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

# Longer than any request. Frees the slot of a process that died holding one.
LEASE_SECONDS = 300

# A sorted set of request ids by expiry time. Atomic, so two requests can't both
# take the last slot; the clock is Redis's own, the same for every process.
_ACQUIRE_SCRIPT = """
local now = tonumber(redis.call("TIME")[1])
redis.call("ZREMRANGEBYSCORE", KEYS[1], "-inf", now)
if redis.call("ZCARD", KEYS[1]) >= tonumber(ARGV[1]) then
    return 0
end
redis.call("ZADD", KEYS[1], now + tonumber(ARGV[3]), ARGV[2])
redis.call("EXPIRE", KEYS[1], ARGV[3])
return 1
"""


@asynccontextmanager
async def running_request(
    redis: Redis, tenant_id: uuid.UUID, max_running: int
) -> AsyncGenerator[bool, None]:
    """
    Yields False if the tenant already has `max_running` requests going. Like
    the rate limiter, lets everything through if Redis is down; the balance
    check, which is in Postgres, still applies.
    """
    key, lease = f"running:tenant:{tenant_id}", uuid.uuid4().hex
    try:
        acquired = bool(
            await redis.register_script(_ACQUIRE_SCRIPT)(
                keys=[key], args=[max_running, lease, LEASE_SECONDS]
            )
        )
    except RedisError:
        logger.warning("Reservation backend unavailable; not limiting concurrent requests.")
        acquired = True
    try:
        yield acquired
    finally:
        try:
            await redis.zrem(key, lease)
        except RedisError:
            logger.warning("Could not release a reservation; it expires by itself.")
