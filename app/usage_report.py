"""
What each tenant used, was charged, and cost us. For operators, not tenants:

    uv run python -m app.usage_report --days 30

Connects as the migration role, because the app's own role can't see across
tenants. Costs are estimates from token counts and MODEL_PRICES_USD_PER_1M.
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import Row, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import settings
from app.db.session import ssl_connect_args
from app.db.tenant_context import role_bypasses_rls
from app.models import CreditTransaction, Tenant, UsageLog
from app.models.credit import CreditTransactionReason


async def usage_by_tenant(db: AsyncSession, since: datetime) -> list[Row]:
    # Joined through the ledger entry each usage row caused, so a difference
    # between the two columns of credits means the books don't match.
    ledger = (
        select(
            CreditTransaction.reference_id.label("usage_id"),
            func.sum(-CreditTransaction.amount).label("credits"),
        )
        .where(CreditTransaction.reason == CreditTransactionReason.USAGE_DEBIT)
        .group_by(CreditTransaction.reference_id)
        .subquery()
    )
    query = (
        select(
            Tenant.name,
            func.count(UsageLog.id).label("requests"),
            func.sum(UsageLog.total_tokens).label("tokens"),
            func.sum(UsageLog.credits_charged).label("credits"),
            func.coalesce(func.sum(ledger.c.credits), 0).label("ledger_credits"),
            func.coalesce(func.sum(UsageLog.cost_usd), 0).label("cost_usd"),
            func.sum(case((UsageLog.cost_usd.is_(None), 1), else_=0)).label("unpriced"),
        )
        .join(UsageLog, UsageLog.tenant_id == Tenant.id)
        .outerjoin(ledger, ledger.c.usage_id == UsageLog.id)
        .where(UsageLog.created_at >= since)
        .group_by(Tenant.id, Tenant.name)
        .order_by(func.sum(UsageLog.credits_charged).desc())
    )
    return list((await db.execute(query)).all())


async def main(days: int) -> None:
    engine = create_async_engine(settings.MIGRATION_DATABASE_URI, connect_args=ssl_connect_args())
    try:
        async with AsyncSession(engine) as db:
            if not await role_bypasses_rls(db):
                raise SystemExit(
                    "This role is bound by row-level security and would see no tenants. "
                    "Set POSTGRES_MIGRATION_USER to one that bypasses it."
                )
            rows = await usage_by_tenant(db, datetime.now(UTC) - timedelta(days=days))
    finally:
        await engine.dispose()
    print(f"{'tenant':30}{'requests':>9}{'tokens':>12}{'credits':>9}{'ledger':>9}{'cost USD':>12}")
    for r in rows:
        notes = []
        if r.unpriced:
            notes.append(f"{r.unpriced} requests without a known price")
        if r.credits != r.ledger_credits:
            notes.append("CREDITS DO NOT MATCH THE LEDGER")
        print(
            f"{r.name[:29]:30}{r.requests:>9}{r.tokens:>12}{r.credits:>9}{r.ledger_credits:>9}"
            f"{r.cost_usd:>12.4f}  {'; '.join(notes)}".rstrip()
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    asyncio.run(main(parser.parse_args().days))
