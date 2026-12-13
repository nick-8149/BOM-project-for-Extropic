from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import timedelta
from typing import List

from app.database import get_db
from app.models.models import AuditLog, User
from app.schemas.user import (
    AdminPasswordReset,
    AdminUserCreate,
    PasswordChange,
    Token,
    UserCreate,
    UserOut,
    UserRoleUpdate,
)
from app.core.security import hash_password, verify_password, create_access_token
from app.api.v1.deps import get_current_active_admin, get_current_user
from app.config import settings

router = APIRouter()


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    """Public registration endpoint. Always enforces non-admin role server-side."""
    username_check = await db.execute(select(User).where(User.username == user_in.username))
    if username_check.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The username is already taken.",
        )

    email_check = await db.execute(select(User).where(User.email == user_in.email))
    if email_check.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists.",
        )

    db_user = User(
        username=user_in.username,
        email=user_in.email,
        password_hash=hash_password(user_in.password),
        role="user",  # Never trust client-supplied roles on public registration
    )
    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)
    return db_user


@router.post("/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    """API token endpoint exchanging username and password for an authentication JWT."""
    result = await db.execute(select(User).where(User.username == form_data.username))
    user = result.scalars().first()

    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    elif not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": create_access_token(user.id, expires_delta=access_token_expires),
        "token_type": "bearer",
    }


@router.get("/users", response_model=List[UserOut])
async def list_users(
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_active_admin),
):
    """Administrator-only endpoint listing system user accounts (no password hashes)."""
    result = await db.execute(select(User).order_by(User.created_at.asc()))
    return result.scalars().all()


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def admin_create_user(
    user_in: AdminUserCreate,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_active_admin),
):
    """Administrator-only endpoint to provision users with an explicit role."""
    username_check = await db.execute(select(User).where(User.username == user_in.username))
    if username_check.scalars().first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The username is already taken.")

    email_check = await db.execute(select(User).where(User.email == user_in.email))
    if email_check.scalars().first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A user with this email already exists.")

    db_user = User(
        username=user_in.username,
        email=user_in.email,
        password_hash=hash_password(user_in.password),
        role=user_in.role,
    )
    db.add(db_user)
    await db.flush()
    db.add(AuditLog(
        user_id=current_admin.id,
        action="Admin Create User",
        entity_type="User",
        entity_id=db_user.id,
        old_values=None,
        new_values={"username": db_user.username, "role": db_user.role},
    ))
    await db.commit()
    await db.refresh(db_user)
    return db_user


@router.patch("/users/{user_id}/role", response_model=UserOut)
async def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_active_admin),
):
    """Administrator-only endpoint to assign or update a user's role."""
    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalars().first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if target.id == current_admin.id and payload.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot revoke their own admin privileges.",
        )

    prev_role = target.role
    target.role = payload.role
    db.add(AuditLog(
        user_id=current_admin.id,
        action="Update User Role",
        entity_type="User",
        entity_id=target.id,
        old_values={"role": prev_role},
        new_values={"role": target.role},
    ))
    await db.commit()
    await db.refresh(target)
    return target


@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_200_OK)
async def admin_reset_password(
    user_id: str,
    payload: AdminPasswordReset,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_active_admin),
):
    """Administrator-only procedure to reset a user's password securely."""
    result = await db.execute(select(User).where(User.id == user_id))
    target = result.scalars().first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    target.password_hash = hash_password(payload.new_password)
    db.add(AuditLog(
        user_id=current_admin.id,
        action="Admin Reset Password",
        entity_type="User",
        entity_id=target.id,
        old_values=None,
        new_values={"password_reset": True},
    ))
    await db.commit()
    return {"status": "password_reset", "user_id": target.id}


@router.post("/change-password", status_code=status.HTTP_200_OK)
async def change_own_password(
    payload: PasswordChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Allow an authenticated user to rotate their own password after verifying the current one."""
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    current_user.password_hash = hash_password(payload.new_password)
    db.add(AuditLog(
        user_id=current_user.id,
        action="Change Password",
        entity_type="User",
        entity_id=current_user.id,
        old_values=None,
        new_values={"password_changed": True},
    ))
    await db.commit()
    return {"status": "password_changed"}


@router.post("/refresh", response_model=Token)
async def refresh_access_token(current_user: User = Depends(get_current_user)):
    """
    Issue a fresh JWT only for an already-authenticated active user whose current
    token is still valid (never extends expired or invalid tokens).
    """
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return {
        "access_token": create_access_token(current_user.id, expires_delta=access_token_expires),
        "token_type": "bearer",
    }
