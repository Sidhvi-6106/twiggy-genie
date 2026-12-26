"""Typed tool outputs. MCP publishes these as each tool's output schema."""
from pydantic import BaseModel


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int
    diet_type: str
    jain: bool
    spice: int
    allergens: list[str]
    rating: float
    eta_minutes: int
    description: str = ""
    blocked_reason: str | None = None   # set when this user must not order it


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    open_now: bool
    eta_minutes: int
    description: str = ""
    dishes: list[DishOut] = []


class SearchOut(BaseModel):
    applied_diet: str
    excluded_allergens: list[str]
    results: list[RestaurantOut]


class MenuOut(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]


class LineOut(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class CartOut(BaseModel):
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    items: list[LineOut] = []
    total: int = 0
    eta_minutes: int = 0
    budget: int = 0
    over_budget: bool = False


class PreviewOut(CartOut):
    confirmation_id: str
    expires_in_seconds: int
    delivery_address: str
    requires_extra_confirmation: bool
    note: str


class OrderOut(BaseModel):
    order_id: str
    status: str
    restaurant_name: str
    items: list[LineOut]
    total: int
    eta_minutes: int
    history: list[dict]
