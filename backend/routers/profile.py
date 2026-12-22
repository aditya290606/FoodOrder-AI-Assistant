from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import ProfileRead, ProfileUpdateRequest
from backend.services.auth import get_user_profile, update_user_profile

router = APIRouter(prefix="/api/me", tags=["profile"])


@router.get("/profile", response_model=ProfileRead)
def read_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileRead:
    return get_user_profile(db, current_user.id)


@router.put("/profile", response_model=ProfileRead)
def write_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileRead:
    return update_user_profile(db, current_user.id, payload)
