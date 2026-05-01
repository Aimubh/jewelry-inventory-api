from decimal import Decimal

from pydantic import BaseModel


class StockSummaryRow(BaseModel):
    branch_id: int
    branch_name: str
    city: str
    total_quantity: int
    total_stock_value: Decimal


class TopProductRow(BaseModel):
    product_id: int
    product_name: str
    sold_quantity: int
    total_sales_value: Decimal
