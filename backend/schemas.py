"""Pydantic v2 request/response schemas for Twiggy Genie."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.models import DietEnum, OrderStatusEnum, VegTypeEnum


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
    text_data: str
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
    text_data: str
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


class AddToCartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(ge=1, le=10)


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=1, le=10)


class CartItemRead(BaseModel):
    item_id: str
    dish_id: str
    name: str
    quantity: int
    unit_price_paise: int
    line_total_paise: int
    veg_type: VegTypeEnum
    jain_friendly: bool
    allergens: list[str]
    prep_minutes: int


class CartRead(BaseModel):
    id: str
    user_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    delivery_address: str | None = None
    items: list[CartItemRead]
    item_count: int
    subtotal_paise: int
    cart_hash: str | None = None


class OrderEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    event_type: str
    payload: dict[str, object]
    created_at: datetime


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    restaurant_id: str
    confirmation_id: str
    status: OrderStatusEnum
    delivery_address: str
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    eta_minutes: int
    items_snapshot: list[dict[str, object]]
    created_at: datetime
    updated_at: datetime
    events: list[OrderEventRead] = Field(default_factory=list)


class PreferenceDishSummary(BaseModel):
    dish_id: str
    name: str
    quantity: int
    times_ordered: int


class RestaurantPreferenceGroup(BaseModel):
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    order_count: int
    last_ordered_at: datetime
    last_total_paise: int
    items: list[PreferenceDishSummary]


class OrderPreferencesResponse(BaseModel):
    total_orders_considered: int
    groups: list[RestaurantPreferenceGroup]


class AdvanceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_status: OrderStatusEnum | None = None


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietEnum
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="", max_length=100)
    budget: int | None = Field(default=None, gt=0)

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, value: list[str]) -> list[str]:
        return _normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def strip_city(cls, value: str) -> str:
        return value.strip()


class EvalTokenResponse(BaseModel):
    token: str


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_address: str | None = Field(default=None, max_length=500)
    acknowledge_high_value: bool = False
    user_lat: float | None = Field(default=None, ge=-90, le=90)
    user_lng: float | None = Field(default=None, ge=-180, le=180)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=1, max_length=64)


class PreviewOrderRead(BaseModel):
    confirmation_id: str
    cart_hash: str
    restaurant_id: str
    restaurant_name: str
    delivery_address: str
    items: list[CartItemRead]
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    eta_minutes: int
    requires_high_value_ack: bool
    high_value_ack: bool
    budget_exceeded: bool = False
    budget_limit_paise: int | None = None
    warnings: list[str] = Field(default_factory=list)
    expires_at: datetime
    summary: str
    message: str


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list)
    confirmation_id: str | None = Field(default=None, max_length=64)
    user_confirmed: bool = False
