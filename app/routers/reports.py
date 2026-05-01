from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Branch, Order, OrderItem, OrderStatus, Product, Stock
from app.db.session import get_db
from app.schemas.reports import StockSummaryRow, TopProductRow


router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/stock-summary", response_model=list[StockSummaryRow])
def get_stock_summary(db: Session = Depends(get_db)) -> list[StockSummaryRow]:
    query = (
        select(
            Branch.id.label("branch_id"),
            Branch.name.label("branch_name"),
            Branch.city.label("city"),
            func.coalesce(func.sum(Stock.quantity), 0).label("total_quantity"),
            func.coalesce(
                func.sum(Stock.quantity * Product.making_charges),
                0,
            ).label("total_stock_value"),
        )
        .join(Stock, Stock.branch_id == Branch.id)
        .join(Product, Product.id == Stock.product_id)
        .where(Product.is_deleted.is_(False))
        .group_by(Branch.id, Branch.name, Branch.city)
        .order_by(Branch.id)
    )

    return [
        StockSummaryRow(
            branch_id=row.branch_id,
            branch_name=row.branch_name,
            city=row.city,
            total_quantity=row.total_quantity,
            total_stock_value=row.total_stock_value,
        )
        for row in db.execute(query).all()
    ]


@router.get("/top-products", response_model=list[TopProductRow])
def get_top_products(
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
) -> list[TopProductRow]:
    query = (
        select(
            Product.id.label("product_id"),
            Product.name.label("product_name"),
            func.sum(OrderItem.quantity).label("sold_quantity"),
            func.sum(OrderItem.quantity * OrderItem.rate_at_order).label("total_sales_value"),
        )
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Product.is_deleted.is_(False),
            Order.status.in_([OrderStatus.confirmed.value, OrderStatus.delivered.value]),
        )
        .group_by(Product.id, Product.name)
        .order_by(func.sum(OrderItem.quantity).desc(), Product.id)
        .limit(5)
    )

    if from_date is not None:
        query = query.where(Order.order_date >= from_date)
    if to_date is not None:
        query = query.where(Order.order_date <= to_date)

    return [
        TopProductRow(
            product_id=row.product_id,
            product_name=row.product_name,
            sold_quantity=row.sold_quantity,
            total_sales_value=row.total_sales_value,
        )
        for row in db.execute(query).all()
    ]
