"""User profile and preferences endpoints (/api/users/me)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import UserRead, UserUpdateRequest

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserRead)
def get_profile(current_user: User = Depends(get_current_user)) -> UserRead:
    """Return the authenticated user's profile and default preferences."""
    return UserRead.model_validate(current_user)


@router.put("/me", response_model=UserRead)
def update_profile(
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserRead:
    """Update the authenticated user's account details and trip preferences."""
    fields = payload.model_fields_set

    if "name" in fields and payload.name is not None:
        current_user.name = payload.name

    if "email" in fields and payload.email is not None:
        if payload.email != current_user.email.lower():
            conflict = db.execute(
                select(User).where(
                    func.lower(User.email) == payload.email,
                    User.id != current_user.id,
                )
            ).scalar_one_or_none()
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This email is already in use",
                )
        current_user.email = payload.email

    if "default_currency" in fields and payload.default_currency is not None:
        current_user.default_currency = payload.default_currency

    if "default_interests" in fields and payload.default_interests is not None:
        current_user.default_interests = payload.default_interests

    if fields:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is already in use",
            ) from exc
        db.refresh(current_user)

    return UserRead.model_validate(current_user)
