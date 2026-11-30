"""Public API payloads."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProductInput(BaseModel):
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    on_hand: int = Field(ge=0, strict=True)
    daily_demand: float = Field(ge=0, allow_inf_nan=False)
    lead_days: int = Field(ge=0, strict=True)
    safety_stock: int = Field(ge=0, strict=True)


class ProductOut(ProductInput):
    model_config = ConfigDict(from_attributes=True)
    id: str
    updated_at: datetime


class RecommendationOut(BaseModel):
    product: ProductOut
    reorder_point: int
    order_quantity: int
    needs_reorder: bool
