from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StockCreate(BaseModel):
    product_id: int = Field(ge=1)
    branch_id: int = Field(ge=1)
    quantity: int = Field(ge=0)
    low_stock_threshold: int = Field(default=5, ge=0)


class StockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    branch_id: int
    quantity: int
    low_stock_threshold: int
    version: int
    updated_at: datetime


class StockTransferRequest(BaseModel):
    product_id: int = Field(ge=1)
    from_branch_id: int = Field(ge=1)
    to_branch_id: int = Field(ge=1)
    quantity: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_branches(self) -> "StockTransferRequest":
        if self.from_branch_id == self.to_branch_id:
            raise ValueError("from_branch_id and to_branch_id must be different")
        return self


class StockTransferResponse(BaseModel):
    product_id: int
    from_branch_id: int
    to_branch_id: int
    quantity: int
    source_stock: StockRead
    destination_stock: StockRead
