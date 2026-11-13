import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.user import UserRole


class SignupRequest(BaseModel):
    tenant_name: str = Field(..., min_length=2, max_length=255)
    full_name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(
        ..., min_length=8, max_length=72, description="Max 72 bytes (bcrypt's hard limit)."
    )


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1)


class AcceptInviteRequest(BaseModel):
    invite_token: str = Field(..., min_length=1)
    full_name: str = Field(..., min_length=1, max_length=255)
    password: str = Field(
        ..., min_length=8, max_length=72, description="Max 72 bytes (bcrypt's hard limit)."
    )


class UserResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    full_name: Optional[str] = None
    role: UserRole
    tenant_id: uuid.UUID
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Seconds until the access token expires")
    user: UserResponse


class InviteCreateRequest(BaseModel):
    email: EmailStr
    role: UserRole = UserRole.MEMBER


class InviteResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    role: UserRole
    invite_token: str = Field(
        ..., description="Raw invite token, shown once. No email delivery is wired up yet."
    )
    expires_at: datetime
    created_at: datetime


class PendingInviteResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    role: UserRole
    expires_at: datetime
    created_at: datetime
    accepted_at: Optional[datetime] = None
    # True for an open invite whose email has since registered an account
    # (so it can no longer be accepted).
    already_registered: bool = False

    model_config = ConfigDict(from_attributes=True)
