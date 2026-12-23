import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_tenant_db
from app.models.tenant import Tenant


class TenantService:
    """Tenant profile reads. Existence/active-ness is already enforced by the
    `get_tenant_db` auth dependency before any route using this runs."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_tenant(self, tenant_id: uuid.UUID) -> Tenant | None:
        return await self.db.get(Tenant, tenant_id)


def get_tenant_service(db: Annotated[AsyncSession, Depends(get_tenant_db)]) -> TenantService:
    return TenantService(db)
