import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """
    Redis-backed circuit breaker, shared across every app/worker process (same
    rationale as the rate limiter in app/core/rate_limit.py): if one process
    just learned a provider is down, every other process should skip it too
    instead of independently re-discovering that via its own timeout.

    Semantics: `failure_threshold` consecutive failures within a rolling
    `cooldown_seconds` window trips the breaker open; while open, `is_open`
    says to skip this provider. Any success (including a post-cooldown probe
    attempt) immediately closes it again -- there's no separate half-open
    state, because the caller is expected to actually attempt the call and
    report the result, which *is* the probe.

    Fails OPEN on a Redis outage: a circuit breaker is an optimization to
    avoid wasting time on a known-dead provider, not a correctness boundary,
    so losing the backend should mean "try the provider anyway", not "treat
    every provider as broken".
    """

    def __init__(
        self,
        redis: Redis,
        failure_threshold: int,
        cooldown_seconds: int,
        key_prefix: str = "circuit",
    ):
        self._redis = redis
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._key_prefix = key_prefix

    def _failures_key(self, name: str) -> str:
        return f"{self._key_prefix}:{name}:failures"

    def _open_key(self, name: str) -> str:
        return f"{self._key_prefix}:{name}:open_until"

    async def is_open(self, name: str) -> bool:
        """True if calls to `name` should be skipped right now."""
        try:
            open_until = await self._redis.get(self._open_key(name))
        except RedisError:
            logger.warning("Circuit breaker backend unavailable; treating %s as closed.", name)
            return False

        if open_until is None:
            return False
        return time.time() < float(open_until)

    async def record_success(self, name: str) -> None:
        """Closes the circuit immediately -- a successful call is proof the
        provider is healthy again, whether or not it was previously open."""
        try:
            await self._redis.delete(self._failures_key(name), self._open_key(name))
        except RedisError:
            logger.warning(
                "Circuit breaker backend unavailable; could not record success for %s.", name
            )

    async def record_failure(self, name: str) -> None:
        try:
            failures_key = self._failures_key(name)
            count = await self._redis.incr(failures_key)
            if count == 1:
                # Start (or restart) the rolling window: a failure streak that
                # goes quiet for a full cooldown no longer counts toward
                # tripping the breaker.
                await self._redis.expire(failures_key, self._cooldown_seconds)

            if count >= self._failure_threshold:
                await self._redis.set(
                    self._open_key(name),
                    time.time() + self._cooldown_seconds,
                    ex=self._cooldown_seconds,
                )
                logger.warning(
                    "Circuit breaker opened for %s after %d consecutive failures; "
                    "skipping it for %ds.",
                    name,
                    count,
                    self._cooldown_seconds,
                )
        except RedisError:
            logger.warning(
                "Circuit breaker backend unavailable; could not record failure for %s.", name
            )
