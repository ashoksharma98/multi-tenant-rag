"""The disposable local Postgres shared by the tests and the retrieval eval."""

import asyncio
import os

import asyncpg
from alembic.config import Config

from alembic import command

APP_ROLE = "ai_engine_app"
APP_PASSWORD = "app-test-password"


def use_local_database(name: str) -> None:
    """
    Points the app at a local database. Call BEFORE importing `app`: real
    environment variables beat `.env`, which may hold a remote database.
    """
    os.environ.update(
        ENVIRONMENT="test",
        RERANK_ENABLED="false",  # tests and the eval baseline don't depend on a local .env
        SECRET_KEY="test-only-signing-key-0123456789-abcdefghij",
        POSTGRES_SERVER="127.0.0.1",
        POSTGRES_PORT=os.environ.get("TEST_POSTGRES_PORT", "55432"),
        POSTGRES_DB=name,
        # The app connects as the restricted role, exactly as in production;
        # only migrations and setup use the superuser.
        POSTGRES_USER=APP_ROLE,
        POSTGRES_PASSWORD=APP_PASSWORD,
        POSTGRES_MIGRATION_USER="postgres",
        POSTGRES_MIGRATION_PASSWORD="postgres",
    )


async def _recreate(name: str) -> None:
    conn = await asyncpg.connect(
        host="127.0.0.1",
        port=int(os.environ["POSTGRES_PORT"]),
        user="postgres",
        password="postgres",
        database="ai_engine_test",
    )
    try:
        # Roles are shared by every database in the server: take turns.
        await conn.execute("SELECT pg_advisory_lock(1)")
        if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", APP_ROLE):
            await conn.execute(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}'")
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


def create_migrated_database() -> None:
    """A fresh database built by the real migrations, not metadata.create_all()."""
    asyncio.run(_recreate(os.environ["POSTGRES_DB"]))
    # No ini file: alembic.ini's logging config would disable app loggers.
    config = Config()
    config.set_main_option("script_location", "alembic")
    command.upgrade(config, "head")
