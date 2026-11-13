import uuid
from typing import Annotated, List

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_current_tenant_id, require_admin
from app.models.user import User
from app.schemas.auth import InviteCreateRequest, InviteResponse, PendingInviteResponse
from app.schemas.credits import CreditStatusResponse
from app.schemas.tenant import TenantResponse
from app.services.auth import AuthService, get_tenant_auth_service
from app.services.credits import CreditService, get_credit_service
from app.services.tenants import TenantService, get_tenant_service

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.get("/me", response_model=TenantResponse)
async def get_my_tenant(
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[TenantService, Depends(get_tenant_service)],
) -> TenantResponse:
    tenant = await service.get_tenant(tenant_id)
    if tenant is None:  # pragma: no cover -- auth dependency already verified it exists
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant not found.")
    return TenantResponse.model_validate(tenant)


@router.get("/me/credits", response_model=CreditStatusResponse)
async def get_my_credits(
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    service: Annotated[CreditService, Depends(get_credit_service)],
) -> CreditStatusResponse:
    tenant, plan = await service.get_credit_status(tenant_id)
    return CreditStatusResponse(
        plan_code=plan.code,
        plan_name=plan.name,
        credit_balance=tenant.credit_balance,
        trial_ends_at=tenant.trial_ends_at,
        next_refill_at=tenant.next_refill_at,
    )


@router.get("/invites", response_model=List[PendingInviteResponse])
async def list_invites(
    admin: Annotated[User, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_tenant_auth_service)],
) -> List[PendingInviteResponse]:
    rows = await service.list_invites(admin.tenant_id)
    results = []
    for invite, is_registered in rows:
        item = PendingInviteResponse.model_validate(invite)
        item.already_registered = is_registered and invite.accepted_at is None
        results.append(item)
    return results


@router.post("/invites", response_model=InviteResponse, status_code=status.HTTP_201_CREATED)
async def create_invite(
    payload: InviteCreateRequest,
    admin: Annotated[User, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_tenant_auth_service)],
) -> InviteResponse:
    """Admin-only. The raw invite token is returned exactly once (no email delivery yet)."""
    invite, raw_token = await service.create_invite(admin.tenant_id, admin, payload)
    return InviteResponse(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        invite_token=raw_token,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
    )
