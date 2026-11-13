from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from redis.asyncio import Redis

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit, get_client_ip, rate_limit_by_ip
from app.core.redis_client import get_redis
from app.models.user import User
from app.schemas.auth import (
    AcceptInviteRequest,
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth import AuthService, get_auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

# Token-bearing responses must never be cached by browsers or proxies.
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _token_response(
    user: User, access_token: str, refresh_token: str, access_expires_at: datetime
) -> TokenResponse:
    expires_in = max(0, int((access_expires_at - datetime.now(timezone.utc)).total_seconds()))
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            rate_limit_by_ip(
                "signup",
                settings.RATE_LIMIT_SIGNUP_PER_IP,
                settings.RATE_LIMIT_SIGNUP_PER_IP_WINDOW_SECONDS,
            )
        )
    ],
)
async def signup(
    payload: SignupRequest,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Create a new tenant together with its first admin user."""
    response.headers.update(_NO_STORE)
    user, _tenant, access, refresh, expires_at = await service.signup(payload)
    return _token_response(user, access, refresh, expires_at)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> TokenResponse:
    # Two independent buckets: per-IP stops one host spraying many accounts,
    # per-email stops a distributed attempt against a single account.
    await enforce_rate_limit(
        redis,
        f"login:ip:{get_client_ip(request)}",
        settings.RATE_LIMIT_LOGIN_PER_IP,
        settings.RATE_LIMIT_LOGIN_PER_IP_WINDOW_SECONDS,
    )
    await enforce_rate_limit(
        redis,
        f"login:email:{payload.email.lower()}",
        settings.RATE_LIMIT_LOGIN_PER_EMAIL,
        settings.RATE_LIMIT_LOGIN_PER_EMAIL_WINDOW_SECONDS,
    )
    response.headers.update(_NO_STORE)
    user, access, refresh, expires_at = await service.login(payload)
    return _token_response(user, access, refresh, expires_at)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[
        Depends(
            rate_limit_by_ip(
                "refresh",
                settings.RATE_LIMIT_REFRESH_PER_IP,
                settings.RATE_LIMIT_REFRESH_PER_IP_WINDOW_SECONDS,
            )
        )
    ],
)
async def refresh(
    payload: RefreshRequest,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Exchange a refresh token for a new access/refresh pair (single-use rotation)."""
    response.headers.update(_NO_STORE)
    user, access, new_refresh, expires_at = await service.refresh(payload.refresh_token)
    return _token_response(user, access, new_refresh, expires_at)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: RefreshRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    """Revoke a refresh token. Idempotent: unknown/already-revoked tokens still return 204."""
    await service.logout(payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserResponse)
async def me(user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return UserResponse.model_validate(user)


@router.post(
    "/invites/accept",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            rate_limit_by_ip(
                "invite_accept",
                settings.RATE_LIMIT_SIGNUP_PER_IP,
                settings.RATE_LIMIT_SIGNUP_PER_IP_WINDOW_SECONDS,
            )
        )
    ],
)
async def accept_invite(
    payload: AcceptInviteRequest,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    """Redeem an invite token: creates the user inside the inviting tenant."""
    response.headers.update(_NO_STORE)
    user, access, refresh, expires_at = await service.accept_invite(payload)
    return _token_response(user, access, refresh, expires_at)
