from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

# Process-wide singleton engine/sessionmaker for the FastAPI app.
# Created lazily so import time never opens a connection, but reused across
# every request instead of opening a brand-new connection pool per request.
_engine: AsyncEngine | None = None


def ssl_connect_args() -> dict:
    # Managed Postgres (Neon, RDS, ...) must be reached over TLS with a verified cert.
    return {"ssl": True} if settings.DB_REQUIRES_SSL else {}


_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Returns the app-wide singleton async engine, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.ASYNC_DATABASE_URI,
            echo=settings.SQL_ECHO,
            # Errors quote the parameters, i.e. question and document text.
            hide_parameters=not settings.SQL_ECHO,
            pool_size=10,
            max_overflow=20,
            # Neon's proxy bridges autosuspend/resume transparently rather than
            # dropping the client connection, so pre_ping's usual job (catching
            # a connection a cloud LB silently killed while idle) buys little
            # here -- and with multi-hundred-ms RTT to Neon, its "SELECT 1" on
            # every single pool checkout was silently doubling the latency of
            # every request. pool_recycle rotates connections on a schedule
            # instead, which protects against staleness without that per-request
            # tax.
            pool_recycle=300,
            connect_args=ssl_connect_args(),
        )
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Returns the app-wide singleton sessionmaker, bound to get_engine()."""
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )
    return _sessionmaker


async def dispose_engine() -> None:
    """Closes the singleton engine's connection pool. Call on app shutdown."""
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a session from the shared engine's pool."""
    async_session = get_sessionmaker()
    async with async_session() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


def create_scoped_sessionmaker() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """
    Creates a standalone engine + sessionmaker for one-shot, non-request contexts
    (Celery tasks, scripts) that run their own event loop per invocation.

    Pooled connections are bound to the event loop that created them, so a
    long-lived pooled engine cannot safely be reused across separate
    `asyncio.run()` calls (each gets a fresh loop). Within one run the pool
    does keep its connection, which saves a login per transaction.

    Caller owns the engine and MUST call `await engine.dispose()` when done.
    """
    engine = create_async_engine(
        settings.ASYNC_DATABASE_URI,
        echo=settings.SQL_ECHO,
        hide_parameters=not settings.SQL_ECHO,
        pool_size=1,
        connect_args=ssl_connect_args(),
    )
    sessionmaker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )
    return engine, sessionmaker
