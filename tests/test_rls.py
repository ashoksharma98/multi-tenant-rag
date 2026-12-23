"""
Isolation enforced by Postgres, with the application's tenant_id filters
deliberately left out: every query here is what a forgotten filter looks like.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import main
from app.db.session import get_sessionmaker
from app.db.tenant_context import allow_email_lookup, role_bypasses_rls
from app.models.analytics import UsageLog
from app.models.auth import TenantInvite
from app.models.chat import ChatMessage, ChatSession, MessageRole
from app.models.document import Document, DocumentChunk
from app.models.user import User
from app.services.ingestion import DocumentIngestionService
from tests.conftest import PASSWORD, Account, QueuedTask, tenant_session
from tests.fakes import FakeEmbeddingService, embed

TENANT_TABLES = [
    "tenants",
    "users",
    "refresh_tokens",
    "tenant_invites",
    "documents",
    "document_chunks",
    "chat_sessions",
    "chat_messages",
    "credit_transactions",
    "usage_logs",
]


@dataclass
class TwoTenants:
    a: Account
    b: Account
    doc_a: uuid.UUID
    doc_b: uuid.UUID


@pytest_asyncio.fixture(loop_scope="session")
async def populated(db: AsyncSession, tenant_a: Account, tenant_b: Account) -> TwoTenants:
    """
    Both tenants have at least one row in every tenant-scoped table. Signup
    creates the tenant, user, refresh token and ledger rows; the rest are
    inserted directly, since going through the API here would be slow.
    """
    docs = []
    for account in (tenant_a, tenant_b):
        tenant_id = account.tenant_id
        doc = Document(
            id=uuid.uuid4(),
            title="notes.txt",
            file_path="notes.txt",
            file_type="text/plain",
            file_size_bytes=1,
            tenant_id=tenant_id,
        )
        chat = ChatSession(id=uuid.uuid4(), tenant_id=tenant_id)
        db.add_all([doc, chat])
        await db.flush()
        content = "The falcon launch code is secret."
        db.add_all(
            [
                DocumentChunk(
                    chunk_index=0,
                    content=content,
                    embedding=embed(content),
                    document_id=doc.id,
                    tenant_id=tenant_id,
                ),
                ChatMessage(
                    session_id=chat.id, tenant_id=tenant_id, role=MessageRole.USER, content="hi"
                ),
                UsageLog(tenant_id=tenant_id, endpoint="test", query_text="q"),
                TenantInvite(
                    tenant_id=tenant_id,
                    email=f"guest-{account.email}",
                    token_hash=uuid.uuid4().hex,
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )
        await db.commit()
        docs.append(doc.id)
    return TwoTenants(tenant_a, tenant_b, *docs)


@pytest_asyncio.fixture(loop_scope="session")
async def as_a(populated: TwoTenants) -> AsyncIterator[AsyncSession]:
    async with tenant_session(populated.a.tenant_id) as session:
        yield session


async def test_app_role_cannot_bypass_rls(clean_state: None) -> None:
    async with get_sessionmaker()() as session:
        assert not await role_bypasses_rls(session)
        owned = await session.execute(
            text("SELECT count(*) FROM pg_tables WHERE tableowner = current_user")
        )
        assert owned.scalar_one() == 0


async def test_app_refuses_to_serve_with_a_role_that_bypasses_rls(
    clean_state: None,
    admin_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await main._check_database_role()
    monkeypatch.setattr(main, "get_sessionmaker", lambda: admin_sessions)
    with pytest.raises(RuntimeError, match="bypasses row-level security"):
        await main._check_database_role()


async def test_every_tenant_table_is_protected(db: AsyncSession) -> None:
    """Fails when someone adds a table with a tenant_id but no policy."""
    rows = await db.execute(
        text(
            """
            SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity
                   AND EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid
                               AND p.polname = 'tenant_isolation')
            FROM pg_class c
            WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
              AND (c.relname = 'tenants' OR EXISTS (
                  SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'))
            """
        )
    )
    assert dict(rows.tuples().all()) == dict.fromkeys(TENANT_TABLES, True)


async def test_unfiltered_select_sees_only_own_rows(
    db: AsyncSession, as_a: AsyncSession, populated: TwoTenants
) -> None:
    own, everyone = {populated.a.tenant_id}, {populated.a.tenant_id, populated.b.tenant_id}
    # One test for all tables: setting up two populated tenants is the slow part.
    for table in TENANT_TABLES:
        column = "id" if table == "tenants" else "tenant_id"
        query = text(f"SELECT DISTINCT {column} FROM {table}")
        assert set((await db.execute(query)).scalars()) == everyone, table
        assert set((await as_a.execute(query)).scalars()) == own, table


async def test_no_tenant_context_returns_zero_rows(populated: TwoTenants) -> None:
    async with get_sessionmaker()() as session:
        for table in TENANT_TABLES:
            query = text(f"SELECT count(*) FROM {table}")
            # On a pooled connection, an expired setting reads as '' rather than
            # NULL. Set one and end the transaction to cover that case as well.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"),
                {"t": str(populated.a.tenant_id)},
            )
            assert (await session.execute(query)).scalar_one() > 0, table
            await session.commit()
            assert (await session.execute(query)).scalar_one() == 0, table
            await session.commit()


async def test_unfiltered_update_and_delete_leave_other_tenants_alone(
    db: AsyncSession, as_a: AsyncSession, populated: TwoTenants
) -> None:
    await as_a.execute(update(Document).values(title="overwritten"))
    await as_a.execute(delete(DocumentChunk))
    await as_a.commit()

    titles = dict((await db.execute(select(Document.id, Document.title))).tuples().all())
    assert titles == {populated.doc_a: "overwritten", populated.doc_b: "notes.txt"}
    left = (await db.execute(select(DocumentChunk.tenant_id).distinct())).scalars().all()
    assert left == [populated.b.tenant_id]


async def test_rows_cannot_be_written_into_another_tenant(
    as_a: AsyncSession, populated: TwoTenants
) -> None:
    with pytest.raises(ProgrammingError, match="row-level security"):
        await as_a.execute(update(Document).values(tenant_id=populated.b.tenant_id))
    await as_a.rollback()

    as_a.add(
        DocumentChunk(
            chunk_index=0,
            content="planted",
            document_id=populated.doc_b,
            tenant_id=populated.b.tenant_id,
        )
    )
    with pytest.raises(ProgrammingError, match="row-level security"):
        await as_a.flush()


async def test_vector_and_keyword_search_respect_rls(
    as_a: AsyncSession, populated: TwoTenants
) -> None:
    vector = select(DocumentChunk.tenant_id).order_by(
        DocumentChunk.embedding.cosine_distance(embed("falcon launch code"))
    )
    keyword = select(DocumentChunk.tenant_id).where(
        DocumentChunk.search_vector.op("@@")(func.websearch_to_tsquery("english", "falcon"))
    )
    for query in (vector, keyword):
        assert (await as_a.execute(query)).scalars().all() == [populated.a.tenant_id]


async def test_context_survives_commit_and_rollback(as_a: AsyncSession) -> None:
    count = select(func.count()).select_from(Document)
    assert (await as_a.execute(count)).scalar_one() == 1
    await as_a.commit()
    assert (await as_a.execute(count)).scalar_one() == 1
    await as_a.rollback()
    assert (await as_a.execute(count)).scalar_one() == 1


async def test_task_for_one_tenant_cannot_touch_anothers_document(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    tenant_b: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
) -> None:
    await client.post(
        "/documents/upload", headers=tenant_b.headers, files={"file": ("b.txt", b"b's text")}
    )
    job = task_queue.pop()
    job.kwargs["tenant_id_str"] = str(tenant_a.tenant_id)
    await job.run()  # to tenant A the document doesn't exist, as if deleted

    # Even as a superuser, whom row-level security doesn't bind, the service
    # checks the tenant itself.
    document_id = uuid.UUID(job.kwargs["document_id_str"])
    await DocumentIngestionService(db, embedder).process_document(
        document_id, tenant_a.tenant_id, tenant_a.user_id
    )

    assert embedder.calls == 0
    assert (await db.execute(select(Document.status))).scalar_one() == "pending"
    assert (await db.execute(select(func.count()).select_from(DocumentChunk))).scalar_one() == 0


async def test_email_lookup_is_read_only_and_exact(populated: TwoTenants) -> None:
    async with get_sessionmaker()() as session:
        await allow_email_lookup(session, [populated.a.email])
        assert (await session.execute(select(User.email))).scalars().all() == [populated.a.email]
        renamed = await session.execute(
            update(User).values(full_name="hacked").returning(User.id),
            execution_options={"synchronize_session": False},
        )
        assert renamed.all() == []


async def test_ledger_is_append_only_for_the_app(as_a: AsyncSession) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        await as_a.execute(text("UPDATE credit_transactions SET amount = 1000000"))


async def test_same_company_name_gets_a_distinct_slug(
    client: AsyncClient, tenant_a: Account
) -> None:
    response = await client.post(
        "/auth/signup",
        json={
            "tenant_name": "Alice Inc",
            "full_name": "Other Alice",
            "email": "other@example.com",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 201
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    slug = (await client.get("/tenants/me", headers=headers)).json()["slug"]
    assert slug.startswith("alice-inc-")


async def test_invite_is_flagged_when_the_email_joins_another_tenant(
    client: AsyncClient, tenant_a: Account
) -> None:
    await client.post(
        "/tenants/invites", headers=tenant_a.headers, json={"email": "dave@example.com"}
    )
    listing = await client.get("/tenants/invites", headers=tenant_a.headers)
    assert [i["already_registered"] for i in listing.json()] == [False]
    await client.post(
        "/auth/signup",
        json={
            "tenant_name": "Dave Inc",
            "full_name": "Dave",
            "email": "dave@example.com",
            "password": PASSWORD,
        },
    )
    listing = await client.get("/tenants/invites", headers=tenant_a.headers)
    assert [i["already_registered"] for i in listing.json()] == [True]
