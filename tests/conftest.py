"""
Shared fixtures. Everything runs against a REAL Postgres (pgvector) and Redis:
index and constraint behaviour can't be trusted from mocks.

    docker compose -f docker-compose.test.yml up -d --wait
    uv run pytest -n 4

Each pytest-xdist worker gets its own database and Redis DB number, so workers
never see each other's rows.
"""

import os

_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
_WORKER_INDEX = int(_WORKER.removeprefix("gw"))
_ADMIN_DB = os.environ.get("TEST_POSTGRES_DB", "ai_engine_test")

# Set BEFORE any `app` import. Real environment variables beat `.env`, so a
# developer's .env (which may hold a remote database and real API keys) is
# never used by tests. Empty values would be ignored (env_ignore_empty) and
# fall back to .env, hence the explicit dummies.
os.environ.update(
    ENVIRONMENT="test",
    SECRET_KEY="test-only-signing-key-0123456789-abcdefghij",
    POSTGRES_SERVER=os.environ.get("TEST_POSTGRES_HOST", "127.0.0.1"),
    POSTGRES_PORT=os.environ.get("TEST_POSTGRES_PORT", "55432"),
    # The app connects as the restricted role, exactly as in production; only
    # migrations and test setup use the superuser.
    POSTGRES_USER="ai_engine_app",
    POSTGRES_PASSWORD="app-test-password",
    POSTGRES_MIGRATION_USER="postgres",
    POSTGRES_MIGRATION_PASSWORD="postgres",
    POSTGRES_DB=f"ai_engine_test_{_WORKER}",
    REDIS_HOST=os.environ.get("TEST_REDIS_HOST", "127.0.0.1"),
    REDIS_PORT=os.environ.get("TEST_REDIS_PORT", "56379"),
    REDIS_DB="0",
    REDIS_RATE_LIMIT_DB=str(1 + _WORKER_INDEX),
    OPENAI_API_KEY="test-dummy",
    AZURE_OPENAI_ENDPOINT="http://127.0.0.1:9",
    OPENAI_DEPLOYMENT_ID="test-dummy",
    GROQ_API_KEY="test-dummy",
)

import uuid  # noqa: E402
from collections.abc import AsyncIterator, Awaitable, Callable  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.core.security as security  # noqa: E402
from alembic import command  # noqa: E402
from app.api.dependencies import get_embedding_service, get_llm_service  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.redis_client import dispose_redis, get_redis  # noqa: E402
from app.db.session import dispose_engine, get_sessionmaker  # noqa: E402
from app.db.tenant_context import tenant_info  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.tasks import ingestion as ingestion_task  # noqa: E402
from tests.fakes import FakeEmbeddingService, FakeLLMService  # noqa: E402

if settings.POSTGRES_SERVER not in ("127.0.0.1", "localhost"):
    pytest.exit("Refusing to run: tests drop databases and must use a local Postgres.", 3)

# Full-strength bcrypt only slows tests down; it isn't what they check.
security.BCRYPT_ROUNDS = 4


async def _recreate_database() -> None:
    conn = await asyncpg.connect(
        host=settings.POSTGRES_SERVER,
        port=settings.POSTGRES_PORT,
        user=settings.POSTGRES_MIGRATION_USER,
        password=settings.POSTGRES_MIGRATION_PASSWORD,
        database=_ADMIN_DB,
    )
    try:
        # Roles are shared by every worker's database: take turns.
        await conn.execute("SELECT pg_advisory_lock(1)")
        role = settings.POSTGRES_USER
        if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role):
            await conn.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{settings.POSTGRES_PASSWORD}'")
        await conn.execute(f'DROP DATABASE IF EXISTS "{settings.POSTGRES_DB}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{settings.POSTGRES_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_database() -> None:
    """A fresh database built by the real migrations, not metadata.create_all()."""
    import asyncio

    asyncio.run(_recreate_database())
    # No ini file: alembic.ini's logging config would disable app loggers.
    config = Config()
    config.set_main_option("script_location", "alembic")
    command.upgrade(config, "head")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def admin_sessions(
    migrated_database: None,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Superuser sessions: they bypass RLS, so tests can set up and inspect any tenant."""
    engine = create_async_engine(settings.MIGRATION_DATABASE_URI)
    yield async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    await engine.dispose()
    await dispose_engine()
    await dispose_redis()


@pytest_asyncio.fixture(loop_scope="session")
async def clean_state(admin_sessions: async_sessionmaker[AsyncSession]) -> None:
    async with admin_sessions() as session:
        # Cascades to every tenant-owned table; the seeded plan is kept.
        await session.execute(text("TRUNCATE tenants CASCADE"))
        await session.commit()
    await get_redis().flushdb()


@pytest_asyncio.fixture(loop_scope="session")
async def db(
    clean_state: None, admin_sessions: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncSession]:
    """Inspects every tenant's rows. To act as the app does, use tenant_session()."""
    async with admin_sessions() as session:
        yield session


def tenant_session(tenant_id: uuid.UUID) -> AsyncSession:
    """A session with the app's own role, scoped to one tenant."""
    return get_sessionmaker()(info=tenant_info(tenant_id))


@pytest.fixture
def embedder() -> FakeEmbeddingService:
    return FakeEmbeddingService()


@pytest.fixture
def llm() -> FakeLLMService:
    return FakeLLMService()


@dataclass
class QueuedTask:
    """Arguments of one process_document_task.delay() call."""

    kwargs: dict[str, str]

    async def run(self) -> None:
        await ingestion_task._async_process_document(
            document_id=uuid.UUID(self.kwargs["document_id_str"]),
            tenant_id=uuid.UUID(self.kwargs["tenant_id_str"]),
            user_id=uuid.UUID(self.kwargs["user_id_str"]),
            file_bytes=bytes.fromhex(self.kwargs["file_bytes_hex"]),
            content_type=self.kwargs["content_type"],
        )


@pytest.fixture
def task_queue(monkeypatch: pytest.MonkeyPatch, embedder: FakeEmbeddingService) -> list[QueuedTask]:
    """Captures enqueued ingestion jobs so a test decides when they run."""
    queue: list[QueuedTask] = []
    monkeypatch.setattr(
        ingestion_task.process_document_task,
        "delay",
        lambda **kwargs: queue.append(QueuedTask(kwargs)),
    )
    monkeypatch.setattr(ingestion_task, "get_embedding_service", lambda: embedder)
    return queue


@pytest_asyncio.fixture(loop_scope="session")
async def client(
    clean_state: None,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
    llm: FakeLLMService,
) -> AsyncIterator[AsyncClient]:
    fastapi_app.dependency_overrides[get_embedding_service] = lambda: embedder
    fastapi_app.dependency_overrides[get_llm_service] = lambda: llm
    async with AsyncClient(
        transport=ASGITransport(app=fastapi_app), base_url="http://test/api/v1"
    ) as http:
        yield http
    fastapi_app.dependency_overrides.clear()


@dataclass
class Account:
    """A signed-up tenant admin."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    refresh_token: str
    headers: dict[str, str]


SignUp = Callable[[str], Awaitable[Account]]
PASSWORD = "correct-horse-battery"


@pytest.fixture
def sign_up(client: AsyncClient) -> SignUp:
    async def _sign_up(name: str) -> Account:
        response = await client.post(
            "/auth/signup",
            json={
                "tenant_name": f"{name} Inc",
                "full_name": name,
                "email": f"{name.lower()}@example.com",
                "password": PASSWORD,
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        return Account(
            tenant_id=uuid.UUID(body["user"]["tenant_id"]),
            user_id=uuid.UUID(body["user"]["id"]),
            email=body["user"]["email"],
            refresh_token=body["refresh_token"],
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )

    return _sign_up


@pytest_asyncio.fixture(loop_scope="session")
async def tenant_a(sign_up: SignUp) -> Account:
    return await sign_up("Alice")


@pytest_asyncio.fixture(loop_scope="session")
async def tenant_b(sign_up: SignUp) -> Account:
    return await sign_up("Bob")


Ingest = Callable[..., Awaitable[str]]


@pytest.fixture
def ingest(client: AsyncClient, task_queue: list[QueuedTask]) -> Ingest:
    """Uploads a text document and runs its background job to completion."""

    async def _ingest(account: Account, content: str, name: str = "notes.txt") -> str:
        response = await client.post(
            "/documents/upload", headers=account.headers, files={"file": (name, content.encode())}
        )
        assert response.status_code == 202, response.text
        await task_queue.pop().run()
        return response.json()["id"]

    return _ingest
