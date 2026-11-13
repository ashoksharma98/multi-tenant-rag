import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_tenant_db
from app.core.config import settings
from app.core.security import (
    create_access_token,
    generate_invite_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.session import get_async_db
from app.models.auth import RefreshToken, TenantInvite
from app.models.tenant import Tenant
from app.models.user import User, UserRole
from app.schemas.auth import AcceptInviteRequest, InviteCreateRequest, LoginRequest, SignupRequest
from app.services.credits import CreditService


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "tenant"


_DUMMY_PASSWORD_HASH = hash_password("timing-equalizer-not-a-real-password")


class AuthService:
    """Owns signup, login, token issuance/rotation, and tenant invite flows."""

    def __init__(self, db: AsyncSession):
        self.db = db

    def _issue_tokens(self, user: User) -> tuple[str, datetime, str]:
        """Creates an access token and a brand-new refresh token row for the user."""
        access_token, access_expires_at = create_access_token(
            user_id=user.id, tenant_id=user.tenant_id, role=user.role
        )
        raw_refresh, refresh_hash, refresh_expires_at = generate_refresh_token()
        self.db.add(
            RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=refresh_expires_at)
        )
        return access_token, access_expires_at, raw_refresh

    async def _unique_slug(self, base_name: str) -> str:
        base_slug = _slugify(base_name)
        slug = base_slug
        for _ in range(5):
            result = await self.db.execute(select(Tenant.id).where(Tenant.slug == slug))
            if result.scalar_one_or_none() is None:
                return slug
            slug = f"{base_slug}-{secrets.token_hex(3)}"
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not generate a unique tenant slug."
        )

    async def signup(self, data: SignupRequest) -> tuple[User, Tenant, str, str, datetime]:
        """Creates a brand-new tenant and its first admin user."""
        email = data.email.lower()
        existing = await self.db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "An account with this email already exists."
            )

        credit_service = CreditService(self.db)
        plan = await credit_service.get_default_plan()
        slug = await self._unique_slug(data.tenant_name)
        tenant = Tenant(id=uuid.uuid4(), name=data.tenant_name, slug=slug)
        credit_service.assign_plan(tenant, plan)  # sets plan_id before the row is ever inserted
        self.db.add(tenant)
        await self.db.flush()

        credit_service.record_initial_grant(tenant, plan)
        await self.db.flush()

        user = User(
            email=email,
            hashed_password=hash_password(data.password),
            full_name=data.full_name,
            role=UserRole.ADMIN,
            tenant_id=tenant.id,
        )
        self.db.add(user)
        await self.db.flush()

        access_token, access_expires_at, raw_refresh = self._issue_tokens(user)
        await self.db.commit()
        # No refresh() needed: id/created_at/updated_at are Python-side
        # defaults (see TimestampMixin), already set in memory before the
        # flush -- commit() with expire_on_commit=False doesn't invalidate
        # them, so re-reading the row would just be a wasted round trip.
        return user, tenant, access_token, raw_refresh, access_expires_at

    async def login(self, data: LoginRequest) -> tuple[User, str, str, datetime]:
        result = await self.db.execute(select(User).where(User.email == data.email.lower()))
        user = result.scalar_one_or_none()

        # Always run a bcrypt comparison, even for unknown emails, so response
        # time doesn't reveal whether an account exists.
        hashed = user.hashed_password if user else _DUMMY_PASSWORD_HASH
        password_ok = verify_password(data.password, hashed)
        if not user or not password_ok:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
        if not user.is_active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated.")

        tenant = await self.db.get(Tenant, user.tenant_id)
        if not tenant or not tenant.is_active:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "This organization's account is inactive."
            )

        access_token, access_expires_at, raw_refresh = self._issue_tokens(user)
        await self.db.commit()
        return user, access_token, raw_refresh, access_expires_at

    async def refresh(self, raw_refresh_token: str) -> tuple[User, str, str, datetime]:
        token_hash = hash_token(raw_refresh_token)
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        stored = result.scalar_one_or_none()

        now = datetime.now(timezone.utc)
        if not stored or stored.revoked_at is not None or stored.expires_at < now:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token.")

        user = await self.db.get(User, stored.user_id)
        if not user or not user.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token.")

        # Rotate: revoke the token just used, issue a brand-new pair.
        stored.revoked_at = now
        access_token, access_expires_at, raw_refresh = self._issue_tokens(user)
        await self.db.commit()
        return user, access_token, raw_refresh, access_expires_at

    async def logout(self, raw_refresh_token: str) -> None:
        token_hash = hash_token(raw_refresh_token)
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        stored = result.scalar_one_or_none()
        if stored and stored.revoked_at is None:
            stored.revoked_at = datetime.now(timezone.utc)
            await self.db.commit()

    async def create_invite(
        self, tenant_id: uuid.UUID, invited_by: User, data: InviteCreateRequest
    ) -> tuple[TenantInvite, str]:
        email = data.email.lower()

        # Emails are unique system-wide and a user belongs to exactly one
        # tenant, so an invite for an already-registered email could never be
        # accepted. Reject it up front instead of creating a dead invite.
        existing_user = await self.db.execute(select(User.tenant_id).where(User.email == email))
        existing_tenant_id = existing_user.scalar_one_or_none()
        if existing_tenant_id is not None:
            if existing_tenant_id == tenant_id:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "This user is already a member of your organization."
                )
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This email is already registered with another workspace and can't be invited.",
            )

        now = datetime.now(timezone.utc)
        existing_invite = await self.db.execute(
            select(TenantInvite).where(
                TenantInvite.tenant_id == tenant_id,
                TenantInvite.email == email,
                TenantInvite.accepted_at.is_(None),
                TenantInvite.expires_at > now,
            )
        )
        if existing_invite.scalar_one_or_none() is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "An active invite already exists for this email."
            )

        raw_token, token_hash = generate_invite_token()
        invite = TenantInvite(
            tenant_id=tenant_id,
            email=email,
            role=data.role,
            token_hash=token_hash,
            invited_by_user_id=invited_by.id,
            expires_at=now + timedelta(hours=settings.INVITE_EXPIRE_HOURS),
        )
        self.db.add(invite)
        await self.db.commit()
        await self.db.refresh(invite)
        return invite, raw_token

    async def list_invites(self, tenant_id: uuid.UUID) -> list[tuple[TenantInvite, bool]]:
        """
        Returns (invite, email_is_registered) pairs. A still-open invite whose
        email has since signed up (anywhere) can never be accepted, so the
        caller can surface it as unavailable instead of "pending".
        """
        registered = exists().where(User.email == TenantInvite.email)
        result = await self.db.execute(
            select(TenantInvite, registered)
            .where(TenantInvite.tenant_id == tenant_id)
            .order_by(TenantInvite.created_at.desc())
        )
        return [(invite, bool(is_registered)) for invite, is_registered in result.all()]

    async def accept_invite(self, data: AcceptInviteRequest) -> tuple[User, str, str, datetime]:
        token_hash = hash_token(data.invite_token)
        result = await self.db.execute(
            select(TenantInvite).where(TenantInvite.token_hash == token_hash)
        )
        invite = result.scalar_one_or_none()

        now = datetime.now(timezone.utc)
        if not invite or invite.accepted_at is not None or invite.expires_at < now:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired invite token.")

        existing_user = await self.db.execute(select(User).where(User.email == invite.email))
        if existing_user.scalar_one_or_none() is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "An account with this email already exists."
            )

        user = User(
            email=invite.email,
            hashed_password=hash_password(data.password),
            full_name=data.full_name,
            role=invite.role,
            tenant_id=invite.tenant_id,
        )
        self.db.add(user)
        invite.accepted_at = now
        await self.db.flush()

        access_token, access_expires_at, raw_refresh = self._issue_tokens(user)
        await self.db.commit()
        # Same reasoning as signup() -- no server-generated columns to re-read.
        return user, access_token, raw_refresh, access_expires_at


def get_auth_service(db: Annotated[AsyncSession, Depends(get_async_db)]) -> AuthService:
    """For routes with no tenant context yet (signup/login/refresh/logout)."""
    return AuthService(db)


def get_tenant_auth_service(db: Annotated[AsyncSession, Depends(get_tenant_db)]) -> AuthService:
    """For routes already inside an authenticated tenant (invites)."""
    return AuthService(db)
