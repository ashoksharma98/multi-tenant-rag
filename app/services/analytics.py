import uuid
from typing import Annotated, List

from fastapi import Depends
from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_tenant_db
from app.models.analytics import UsageLog


class AnalyticsService:
    """Read-only usage/cost observability queries for a tenant."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_logs(
        self, tenant_id: uuid.UUID, limit: int = 50, user_id: uuid.UUID | None = None
    ) -> List[UsageLog]:
        query = select(UsageLog).where(UsageLog.tenant_id == tenant_id)
        if user_id is not None:
            query = query.where(UsageLog.user_id == user_id)
        query = query.order_by(UsageLog.created_at.desc()).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_usage_summary(self, tenant_id: uuid.UUID) -> Row:
        query = select(
            func.count(UsageLog.id).label("total_queries"),
            func.coalesce(func.sum(UsageLog.prompt_tokens), 0).label("total_prompt_tokens"),
            func.coalesce(func.sum(UsageLog.completion_tokens), 0).label("total_completion_tokens"),
            func.coalesce(func.sum(UsageLog.total_tokens), 0).label("total_tokens_consumed"),
            func.coalesce(func.sum(UsageLog.credits_charged), 0).label("total_credits_charged"),
            func.coalesce(func.avg(UsageLog.latency_ms), 0.0).label("avg_latency_ms"),
        ).where(UsageLog.tenant_id == tenant_id)

        result = await self.db.execute(query)
        return result.one()


def get_analytics_service(db: Annotated[AsyncSession, Depends(get_tenant_db)]) -> AnalyticsService:
    return AnalyticsService(db)
