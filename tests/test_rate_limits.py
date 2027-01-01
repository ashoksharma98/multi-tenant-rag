"""Request limits and what a tenant's remaining credits allow."""

import asyncio
import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import reservations
from app.core.config import settings
from app.core.redis_client import get_redis
from app.core.reservations import running_request
from app.models.analytics import UsageLog
from app.models.tenant import Tenant
from tests.conftest import PASSWORD, Account, Ingest, QueuedTask
from tests.fakes import FakeEmbeddingService, FakeLLMService


async def _search(client: AsyncClient, account: Account) -> Response:
    return await client.post("/search", headers=account.headers, json={"query": "x"})


async def _add_member(client: AsyncClient, admin: Account) -> Account:
    invite = await client.post(
        "/tenants/invites", headers=admin.headers, json={"email": "member@example.com"}
    )
    assert invite.status_code == 201, invite.text
    response = await client.post(
        "/auth/invites/accept",
        json={
            "invite_token": invite.json()["invite_token"],
            "full_name": "Member",
            "password": PASSWORD,
        },
    )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    return Account(
        tenant_id=admin.tenant_id,
        user_id=uuid.UUID(body["user"]["id"]),
        email=body["user"]["email"],
        refresh_token=body["refresh_token"],
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )


async def _set_balance(db: AsyncSession, account: Account, credits: int) -> None:
    await db.execute(
        update(Tenant).where(Tenant.id == account.tenant_id).values(credit_balance=credits)
    )
    await db.commit()


async def _balance(db: AsyncSession, account: Account) -> int:
    balance = await db.scalar(select(Tenant.credit_balance).where(Tenant.id == account.tenant_id))
    assert balance is not None
    return balance


async def test_one_user_cannot_use_up_the_whole_tenants_budget(
    client: AsyncClient, tenant_a: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_AI_PER_USER", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_AI_PER_TENANT", 4)
    member = await _add_member(client, tenant_a)
    statuses = [(await _search(client, tenant_a)).status_code for _ in range(8)]
    assert statuses == [200, 200] + [429] * 6
    assert (await _search(client, member)).status_code == 200


async def test_tenant_budget_is_shared_by_its_users_and_by_no_one_else(
    client: AsyncClient, tenant_a: Account, tenant_b: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_AI_PER_TENANT", 2)
    member = await _add_member(client, tenant_a)
    assert (await _search(client, tenant_a)).status_code == 200
    assert (await _search(client, member)).status_code == 200
    blocked = await _search(client, member)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 61
    assert (await _search(client, tenant_b)).status_code == 200


async def test_every_route_counts_towards_the_tenants_ceiling(
    client: AsyncClient, tenant_a: Account, tenant_b: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_API_PER_TENANT", 3)
    paths = ("/documents", "/tenants/me", "/chat/sessions", "/documents")
    statuses = [(await client.get(p, headers=tenant_a.headers)).status_code for p in paths]
    assert statuses == [200, 200, 200, 429]
    assert (await client.get("/documents", headers=tenant_b.headers)).status_code == 200


@pytest.mark.parametrize("stream", [False, True])
async def test_running_requests_reserve_the_last_credits(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    ingest: Ingest,
    llm: FakeLLMService,
    monkeypatch: pytest.MonkeyPatch,
    stream: bool,
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    await _set_balance(db, tenant_a, settings.CREDIT_RESERVE_PER_REQUEST + 1)  # enough for two
    answering, finish = asyncio.Semaphore(0), asyncio.Event()

    async def slow_answer(*_: object, **__: object) -> str:
        answering.release()
        await finish.wait()
        return "Done [Chunk 1]."

    async def slow_stream(*_: object, **__: object) -> AsyncGenerator[str, None]:
        yield "Done "  # the response has started; the request is not over yet
        answering.release()
        await finish.wait()
        yield "[Chunk 1]."

    monkeypatch.setattr(llm, "generate_response", slow_answer)
    monkeypatch.setattr(llm, "stream_response", slow_stream)

    async def ask() -> Response:
        return await client.post(
            "/rag/chat",
            headers=tenant_a.headers,
            json={"query": "When are refunds issued?", "stream": stream},
        )

    running = [asyncio.create_task(ask()) for _ in range(2)]
    try:
        for _ in running:
            await asyncio.wait_for(answering.acquire(), 10)
        refused = await ask()
        assert refused.status_code == 429
        assert "still running" in refused.json()["detail"]
    finally:
        finish.set()
    assert [r.status_code for r in await asyncio.gather(*running)] == [200, 200]
    # Both are charged and have given back their reservation.
    assert await _balance(db, tenant_a) == settings.CREDIT_RESERVE_PER_REQUEST - 1
    assert (await ask()).status_code == 200


async def test_reservation_is_released_after_an_error(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, embedder: FakeEmbeddingService
) -> None:
    await _set_balance(db, tenant_a, 1)
    embedder.error = RuntimeError("provider down")
    with pytest.raises(RuntimeError):
        await _search(client, tenant_a)
    embedder.error = None
    assert (await _search(client, tenant_a)).status_code == 200


async def test_reservation_of_a_dead_process_expires(
    clean_state: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id, redis = uuid.uuid4(), get_redis()
    monkeypatch.setattr(reservations, "LEASE_SECONDS", 1)
    async with running_request(redis, tenant_id, 1) as first:
        async with running_request(redis, tenant_id, 1) as second:
            assert (first, second) == (True, False)
        await asyncio.sleep(2.1)
        async with running_request(redis, tenant_id, 1) as third:
            assert third


async def test_credits_are_still_enforced_when_redis_is_down(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: object, **__: object) -> None:
        raise RedisConnectionError

    monkeypatch.setattr(Redis, "execute_command", down)
    assert (await _search(client, tenant_a)).status_code == 200
    await _set_balance(db, tenant_a, 0)
    assert (await _search(client, tenant_a)).status_code == 402


async def test_document_too_expensive_for_the_balance_is_never_embedded(
    client: AsyncClient,
    db: AsyncSession,
    tenant_a: Account,
    task_queue: list[QueuedTask],
    embedder: FakeEmbeddingService,
    ingest: Ingest,
) -> None:
    await _set_balance(db, tenant_a, 1)
    text = " ".join(f"word{i}" for i in range(6000))  # costs more than one credit
    upload = {"file": ("big.txt", text.encode())}
    response = await client.post("/documents/upload", headers=tenant_a.headers, files=upload)
    assert response.status_code == 202
    with pytest.raises(Exception, match="Not enough credits"):
        await task_queue.pop().run()

    document = (await client.get("/documents", headers=tenant_a.headers)).json()[0]
    assert document["status"].lower() == "failed"
    assert document["error_message"] == "Not enough credits to process this document."
    assert embedder.calls == 0
    assert await _balance(db, tenant_a) == 1
    assert await db.scalar(select(func.count(UsageLog.id))) == 0

    # Uploading it again works once there are credits.
    await _set_balance(db, tenant_a, 100)
    await ingest(tenant_a, text, name="big.txt")
    document = (await client.get("/documents", headers=tenant_a.headers)).json()[0]
    assert document["status"].lower() == "completed"
