"""Pydantic v2 request/response schemas for Twiggy Genie."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.models import DietEnum, VegTypeEnum


def _normalize_allergens(values: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in values:
        item = raw.strip().lower()
        if item and item not in seen:
            seen.add(item)
            normalized.append(item)
    return normalized


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    address: str
    diet: DietEnum
    allergens: list[str]
    city: str
    default_budget: int | None = None


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str | None = Field(default=None, max_length=500)
    diet: DietEnum | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, max_length=100)
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _normalize_allergens(value)

    @field_validator("address", "city")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    address: str = Field(default="", max_length=500)
    diet: DietEnum = DietEnum.veg
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="", max_length=100)
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str]) -> list[str]:
        return _normalize_allergens(value)

    @field_validator("address", "city")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user_id: str


class SignupResponse(BaseModel):
    user: ProfileRead
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime


class RestaurantSearchItem(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float
    prep_time_minutes: int
    eta_minutes: int
    min_dish_price: int


class RestaurantSearchResponse(BaseModel):
    items: list[RestaurantSearchItem]
    total: int
    limit: int
    offset: int


class DishMenuItem(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegTypeEnum
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    price_paise: int
    prep_minutes: int
    rating: float
    safe_for_user: bool
    unsafe_reasons: list[str]


class RestaurantMenuResponse(BaseModel):
    restaurant: RestaurantSearchItem
    dishes: list[DishMenuItem]
