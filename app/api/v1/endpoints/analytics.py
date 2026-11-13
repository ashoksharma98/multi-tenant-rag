from typing import Annotated, List

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_current_user
from app.models.user import User, UserRole
from app.schemas.analytics import TenantUsageSummary, UsageLogResponse
from app.services.analytics import AnalyticsService, get_analytics_service

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary", response_model=TenantUsageSummary)
async def usage_summary(
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
) -> TenantUsageSummary:
    row = await service.get_usage_summary(user.tenant_id)
    return TenantUsageSummary(
        tenant_id=user.tenant_id,
        total_queries=row.total_queries,
        total_prompt_tokens=row.total_prompt_tokens,
        total_completion_tokens=row.total_completion_tokens,
        total_tokens_consumed=row.total_tokens_consumed,
        total_credits_charged=row.total_credits_charged,
        avg_latency_ms=float(row.avg_latency_ms),
    )


@router.get("/logs", response_model=List[UsageLogResponse])
async def usage_logs(
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> List[UsageLogResponse]:
    """Admins see every log in the tenant; members only see their own queries."""
    only_user = None if user.role == UserRole.ADMIN else user.id
    logs = await service.list_logs(user.tenant_id, limit=limit, user_id=only_user)
    return [UsageLogResponse.model_validate(log) for log in logs]
