from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import OrderStatus


class OrderItemCreate(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(gt=0)


class OrderCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=160)
    customer_phone: str = Field(min_length=7, max_length=30)
    branch_id: int = Field(ge=1)
    items: list[OrderItemCreate] = Field(min_length=1, max_length=100)
    confirm: bool = True

    @field_validator("items")
    @classmethod
    def merge_duplicate_products(
        cls,
        items: list[OrderItemCreate],
    ) -> list[OrderItemCreate]:
        quantities_by_product: dict[int, int] = {}
        for item in items:
            quantities_by_product[item.product_id] = (
                quantities_by_product.get(item.product_id, 0) + item.quantity
            )
        return [
            OrderItemCreate(product_id=product_id, quantity=quantity)
            for product_id, quantity in sorted(quantities_by_product.items())
        ]


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity: int
    rate_at_order: Decimal


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_name: str
    customer_phone: str
    branch_id: int
    order_date: datetime
    status: OrderStatus
    created_at: datetime
    items: list[OrderItemRead]


class BulkOrdersRequest(BaseModel):
    orders: list[OrderCreate] = Field(min_length=1, max_length=100)


class BulkOrderResult(BaseModel):
    index: int
    status: Literal["created", "failed"]
    order_id: int | None = None
    error: str | None = None
    code: str | None = None


class BulkOrdersResponse(BaseModel):
    total: int
    succeeded: int
    failed: int
    results: list[BulkOrderResult]
