"""The migrations can be undone, and they produce exactly the schema of the models."""

import pytest
from alembic.config import Config

from alembic import command
from app.core.config import settings
from tests.local_db import create_migrated_database


def test_migrations_go_down_and_up_and_match_the_models(monkeypatch: pytest.MonkeyPatch) -> None:
    # Its own database: the other tests are using theirs.
    name = f"{settings.POSTGRES_DB}_migrations"
    monkeypatch.setenv("POSTGRES_DB", name)
    monkeypatch.setattr(settings, "POSTGRES_DB", name)
    config = Config()
    config.set_main_option("script_location", "alembic")

    create_migrated_database()
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
