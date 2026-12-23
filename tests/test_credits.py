import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_sessionmaker
from app.models.credit import CreditTransaction
from app.models.tenant import Tenant
from app.services.credits import CreditService
from tests.conftest import Account


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [((0, 0, 1), 1), ((1000, 1000, 0), 3), ((1001, 0, 0), 2), ((0, 0, 25_000), 3)],
)
def test_cost_rounds_up_with_a_minimum(tokens: tuple[int, int, int], expected: int) -> None:
    assert CreditService(None).compute_cost(*tokens) == expected  # type: ignore[arg-type]


async def _charge(account: Account) -> None:
    async with get_sessionmaker()() as session:
        await CreditService(session).charge(
            tenant_id=account.tenant_id,
            user_id=account.user_id,
            endpoint="test",
            query_text="q",
            prompt_tokens=1000,
            completion_tokens=0,
            embedding_tokens=0,
            chunks_retrieved=0,
            latency_ms=0.0,
        )


async def test_concurrent_charges_are_all_applied_and_match_the_ledger(
    db: AsyncSession, tenant_a: Account
) -> None:
    start = (await db.get_one(Tenant, tenant_a.tenant_id)).credit_balance
    await asyncio.gather(*(_charge(tenant_a) for _ in range(10)))

    tenant = await db.get_one(Tenant, tenant_a.tenant_id, populate_existing=True)
    ledger = await db.execute(
        select(func.sum(CreditTransaction.amount)).where(
            CreditTransaction.tenant_id == tenant_a.tenant_id
        )
    )
    assert tenant.credit_balance == start - 10 == ledger.scalar_one()


@pytest.mark.parametrize(
    "blocked_by",
    [{"credit_balance": 0}, {"trial_ends_at": datetime.now(UTC) - timedelta(days=1)}],
    ids=["no-balance", "trial-over"],
)
async def test_exhausted_tenant_gets_402(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, blocked_by: dict[str, object]
) -> None:
    await db.execute(update(Tenant).where(Tenant.id == tenant_a.tenant_id).values(**blocked_by))
    await db.commit()
    response = await client.post("/search", headers=tenant_a.headers, json={"query": "x"})
    assert response.status_code == 402
