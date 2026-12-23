"""
Tells Postgres which tenant a session acts for, so the row-level security
policies can enforce it (see the enable_row_level_security migration).

Settings are transaction-local, so nothing can leak through the connection
pool. Services commit several times per request, so they are re-applied at the
start of EVERY transaction. With no tenant set, queries return zero rows.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

_SETTINGS_KEY = "rls_settings"
_SET_LOCAL = text("SELECT set_config(:name, :value, true)")


def tenant_info(tenant_id: uuid.UUID) -> dict[str, dict[str, str]]:
    """`info=` for opening a session already scoped to a tenant: maker(info=tenant_info(id))."""
    return {_SETTINGS_KEY: {"app.tenant_id": str(tenant_id)}}


async def set_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Scopes the session to a tenant, for its current and all later transactions."""
    await _apply(session, "app.tenant_id", str(tenant_id))


async def allow_email_lookup(session: AsyncSession, emails: Iterable[str]) -> None:
    """Lets the session READ the users with exactly these emails, in any tenant."""
    await _apply(session, "app.lookup_emails", "\n".join(emails))


async def allow_token_lookup(session: AsyncSession, token_hash: str) -> None:
    """Lets the session READ the refresh token or invite with exactly this hash."""
    await _apply(session, "app.lookup_token_hash", token_hash)


async def _apply(session: AsyncSession, name: str, value: str) -> None:
    # If no transaction is open yet, the listener below applies it on begin.
    session.info.setdefault(_SETTINGS_KEY, {})[name] = value
    if session.in_transaction():
        await session.execute(_SET_LOCAL, {"name": name, "value": value})


@event.listens_for(Session, "after_begin")
def _apply_on_begin(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    if transaction.nested:
        return  # savepoints inherit the outer transaction's settings
    for name, value in session.info.get(_SETTINGS_KEY, {}).items():
        connection.execute(_SET_LOCAL, {"name": name, "value": value})


_ROLE_CHECK = text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")


async def role_bypasses_rls(session: AsyncSession) -> bool:
    """Superusers and BYPASSRLS roles skip every policy, silently."""
    return bool((await session.execute(_ROLE_CHECK)).scalar_one())
