"""
What /ready reports. Only the database decides whether this instance should get
traffic. Without Redis or a provider parts of the app still work, and failing
the check would take every instance out at once, so those are only reported.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from sqlalchemy import text

from app.core.config import settings
from app.core.redis_client import get_redis
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 2.0
# So that frequent probes don't become load of their own.
_CACHE_SECONDS = {"database": 2.0, "redis": 2.0}
_PROVIDER_CACHE_SECONDS = 30.0
_cache: dict[str, tuple[float, bool]] = {}


async def _database() -> None:
    async with get_sessionmaker()() as db:
        await db.execute(text("SELECT 1"))


async def _redis() -> None:
    await get_redis().ping()


def _reachable(url: str) -> Callable[[], Awaitable[None]]:
    async def connect() -> None:
        # A TLS handshake: proves the provider can be reached without sending a
        # key or paying for a request. It doesn't prove that the key works.
        parts = urlsplit(url)
        _, writer = await asyncio.open_connection(parts.hostname, parts.port or 443, ssl=True)
        writer.close()

    return connect


def _checks() -> dict[str, Callable[[], Awaitable[None]]]:
    checks: dict[str, Callable[[], Awaitable[None]]] = {"database": _database, "redis": _redis}
    if settings.GROQ_API_KEY:
        checks["groq"] = _reachable("https://api.groq.com")
    if settings.AZURE_OPENAI_ENDPOINT:
        checks["azure_openai"] = _reachable(settings.AZURE_OPENAI_ENDPOINT)
    return checks


async def _run(name: str, check: Callable[[], Awaitable[None]]) -> bool:
    cached = _cache.get(name)
    if cached and time.monotonic() - cached[0] < _CACHE_SECONDS.get(name, _PROVIDER_CACHE_SECONDS):
        return cached[1]
    try:
        await asyncio.wait_for(check(), _TIMEOUT_SECONDS)
        ok = True
    except Exception as e:
        logger.warning("Readiness check %s failed: %s", name, type(e).__name__)
        ok = False
    _cache[name] = (time.monotonic(), ok)
    return ok


async def check_readiness() -> tuple[str, dict[str, bool]]:
    checks = _checks()
    results = await asyncio.gather(*(_run(name, check) for name, check in checks.items()))
    ok = dict(zip(checks, results, strict=True))
    if not ok["database"]:
        return "unavailable", ok
    return ("ready" if all(ok.values()) else "degraded"), ok
