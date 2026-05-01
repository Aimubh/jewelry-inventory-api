from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProductCategory(str, Enum):
    ring = "ring"
    necklace = "necklace"
    bracelet = "bracelet"
    earrings = "earrings"
    pendant = "pendant"
    chain = "chain"
    bangle = "bangle"


class MetalType(str, Enum):
    gold = "gold"
    silver = "silver"
    platinum = "platinum"
    diamond = "diamond"


class Purity(str, Enum):
    k14 = "14K"
    k18 = "18K"
    k22 = "22K"
    k24 = "24K"
    sterling = "925"
    platinum_950 = "950"


class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    category: ProductCategory
    metal_type: MetalType
    purity: Purity
    gross_weight: Decimal = Field(ge=0, max_digits=10, decimal_places=3)
    net_weight: Decimal = Field(ge=0, max_digits=10, decimal_places=3)
    making_charges: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="after")
    def validate_weights(self) -> "ProductBase":
        if self.net_weight > self.gross_weight:
            raise ValueError("net_weight must be less than or equal to gross_weight")
        return self


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: ProductCategory | None = None
    metal_type: MetalType | None = None
    purity: Purity | None = None
    gross_weight: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    net_weight: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    making_charges: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    version: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_partial_weights(self) -> "ProductUpdate":
        if (
            self.gross_weight is not None
            and self.net_weight is not None
            and self.net_weight > self.gross_weight
        ):
            raise ValueError("net_weight must be less than or equal to gross_weight")
        return self


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str
    metal_type: str
    purity: str
    gross_weight: Decimal
    net_weight: Decimal
    making_charges: Decimal
    is_deleted: bool
    version: int
    created_at: datetime
    updated_at: datetime
