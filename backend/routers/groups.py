from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.deps import get_current_user
from backend.models import DietEnum, User
from backend.schemas import CartRead
from backend.security import TokenError, decode_access_token
from backend.services.groups import (
    GroupOrderError,
    GroupOrderRead,
    add_group_item,
    create_group_order,
    get_group_order,
    merge_group_into_host_cart,
    remove_group_item,
)

router = APIRouter(prefix="/api/groups", tags=["groups"])
_opt_bearer = HTTPBearer(auto_error=False)


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    restaurant_id: str = Field(min_length=1, max_length=16)


class AddGroupItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    participant_name: str = Field(min_length=1, max_length=80)
    participant_diet: DietEnum = DietEnum.veg
    participant_allergens: list[str] = Field(default_factory=list)
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=10)


def _optional_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_opt_bearer),
    settings: Settings = Depends(get_settings),
) -> str | None:
    if credentials is None or not credentials.credentials:
        return None
    try:
        return decode_access_token(credentials.credentials, settings=settings)
    except TokenError:
        return None


@router.post("", response_model=GroupOrderRead, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateGroupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderRead:
    try:
        return create_group_order(db, current_user, payload.restaurant_id)
    except GroupOrderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{code}", response_model=GroupOrderRead)
def read_group(
    code: str,
    viewer_user_id: str | None = Depends(_optional_user_id),
    db: Session = Depends(get_db),
) -> GroupOrderRead:
    try:
        return get_group_order(db, code, viewer_user_id=viewer_user_id)
    except GroupOrderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/{code}/items", response_model=GroupOrderRead, status_code=status.HTTP_201_CREATED)
def add_item_to_group(
    code: str,
    payload: AddGroupItemRequest,
    db: Session = Depends(get_db),
) -> GroupOrderRead:
    try:
        return add_group_item(
            db,
            code,
            participant_name=payload.participant_name,
            participant_diet=payload.participant_diet,
            participant_allergens=payload.participant_allergens,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
        )
    except GroupOrderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.delete("/{code}/items/{item_id}", response_model=GroupOrderRead)
def delete_item_from_group(
    code: str,
    item_id: str,
    db: Session = Depends(get_db),
) -> GroupOrderRead:
    try:
        return remove_group_item(db, code, item_id)
    except GroupOrderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/{code}/merge", response_model=CartRead)
def merge_group_order(
    code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartRead:
    try:
        return merge_group_into_host_cart(db, current_user, code)
    except GroupOrderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
