"""Typed Pydantic v2 input and output schemas for all Twiggy Genie MCP tools."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas import (
    CartRead,
    OrderRead,
    PreviewOrderRead,
    RestaurantMenuResponse,
    RestaurantSearchResponse,
)

T = TypeVar("T")


class ToolError(BaseModel):
    """Structured error object returned by MCP tools instead of stack traces."""

    code: str
    message: str


class ToolResponse(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    error: ToolError | None = None


class SearchRestaurantsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(
        default=None,
        description="Search dish names, restaurant names, or cuisine keywords (e.g. 'dosa', 'paneer biryani').",
    )
    cuisine: str | None = Field(default=None, description="Exact cuisine filter (case-insensitive).")
    veg_only: bool = Field(default=False, description="Only restaurants with vegetarian dishes.")
    jain_only: bool = Field(default=False, description="Only restaurants with Jain-friendly dishes.")
    max_price: int | None = Field(default=None, gt=0, description="Maximum dish price in rupees.")
    min_rating: float | None = Field(default=None, ge=0, le=5, description="Minimum restaurant rating (0-5).")
    max_eta_minutes: int | None = Field(default=None, gt=0, description="Maximum delivery ETA in minutes.")
    city: str | None = Field(default=None, description="City name filter (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune). Defaults to user's saved city.")
    user_lat: float | None = Field(default=None, ge=-90, le=90, description="Optional user latitude.")
    user_lng: float | None = Field(default=None, ge=-180, le=180, description="Optional user longitude.")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum results per page (1-100).")
    offset: int = Field(default=0, ge=0, description="Pagination offset.")


class GetMenuInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(min_length=1, max_length=16, description="Restaurant ID (e.g. R001).")
    user_lat: float | None = Field(default=None, ge=-90, le=90, description="Optional user latitude.")
    user_lng: float | None = Field(default=None, ge=-180, le=180, description="Optional user longitude.")


class AddToCartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=16, description="Dish ID (e.g. D0001).")
    quantity: int = Field(ge=1, le=10, description="Quantity to add (must be between 1 and 10).")


class PreviewOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_address: str | None = Field(default=None, max_length=500, description="Optional delivery address override.")
    acknowledge_high_value: bool = Field(
        default=False,
        description="Must be true to confirm orders whose total exceeds ₹2,000.",
    )
    user_lat: float | None = Field(default=None, ge=-90, le=90, description="Optional user latitude.")
    user_lng: float | None = Field(default=None, ge=-180, le=180, description="Optional user longitude.")


class PlaceOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=1, max_length=64, description="Confirmation ID returned by preview_order.")
    acknowledge_high_value: bool = Field(
        default=False,
        description="Must be true when placing an order exceeding ₹2,000.",
    )


class TrackOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=64, description="Order ID to track.")


class CancelOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=64, description="Order ID to cancel.")


# Concrete typed output models for MCP schema generation.
SearchRestaurantsOutput = ToolResponse[RestaurantSearchResponse]
GetMenuOutput = ToolResponse[RestaurantMenuResponse]
CartToolOutput = ToolResponse[CartRead]
PreviewOrderOutput = ToolResponse[PreviewOrderRead]
PlaceOrderOutput = ToolResponse[OrderRead]
TrackOrderOutput = ToolResponse[OrderRead]
CancelOrderOutput = ToolResponse[OrderRead]
