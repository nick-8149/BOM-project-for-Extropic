from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional
from datetime import datetime

ALLOWED_ROLES = {"user", "engineer", "analyst", "admin"}


class UserBase(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr


class UserCreate(UserBase):
    """Public registration schema; any client-supplied role is ignored server-side."""
    password: str = Field(..., min_length=8)


class AdminUserCreate(UserBase):
    """Administrator user provisioning schema supporting explicit role assignment."""
    password: str = Field(..., min_length=8)
    role: str = "engineer"

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        norm = (v or "").strip().lower()
        if norm not in ALLOWED_ROLES:
            raise ValueError(f"Invalid role. Must be one of: {', '.join(sorted(ALLOWED_ROLES))}")
        return norm


class UserRoleUpdate(BaseModel):
    """Administrator-only role update payload."""
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        norm = (v or "").strip().lower()
        if norm not in ALLOWED_ROLES:
            raise ValueError(f"Invalid role. Must be one of: {', '.join(sorted(ALLOWED_ROLES))}")
        return norm


class AdminPasswordReset(BaseModel):
    """Administrator-initiated password reset payload."""
    new_password: str = Field(..., min_length=8)


class PasswordChange(BaseModel):
    """Authenticated user self-service password change payload."""
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8)


class UserOut(BaseModel):
    """Serialized user profile (tolerates str email and nullable created_at for legacy/SQL-inserted rows)."""
    id: str
    username: str
    email: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    user_id: Optional[str] = None
