import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db.models import AuditLog, Branch, Order, OrderItem, OrderStatus, Product, Stock
from app.db.session import SessionLocal, get_db
from app.errors import APIError
from app.schemas.orders import (
    BulkOrderResult,
    BulkOrdersRequest,
    BulkOrdersResponse,
    OrderCreate,
    OrderItemCreate,
    OrderRead,
    OrderStatusUpdate,
)
from app.services.rate_limiter import rate_limit_order_requests


router = APIRouter(prefix="/orders", tags=["orders"])
logger = logging.getLogger(__name__)

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    OrderStatus.pending.value: {OrderStatus.confirmed.value, OrderStatus.failed.value},
    OrderStatus.confirmed.value: {OrderStatus.delivered.value, OrderStatus.failed.value},
    OrderStatus.delivered.value: set(),
    OrderStatus.failed.value: set(),
}


def _status_value(value: OrderStatus | str) -> str:
    return value.value if isinstance(value, OrderStatus) else value


def _branch_or_404(db: Session, branch_id: int) -> Branch:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise APIError(404, "branch not found", "BRANCH_NOT_FOUND")
    return branch


def _products_by_id_or_error(
    db: Session,
    product_ids: list[int],
) -> dict[int, Product]:
    products = list(
        db.scalars(
            select(Product).where(
                Product.id.in_(product_ids),
                Product.is_deleted.is_(False),
            )
        ).all()
    )
    products_by_id = {product.id: product for product in products}
    missing_ids = sorted(set(product_ids) - set(products_by_id))
    if missing_ids:
        raise APIError(
            404,
            f"product not found: {missing_ids[0]}",
            "PRODUCT_NOT_FOUND",
        )
    return products_by_id


def _locked_stock_by_product_or_error(
    db: Session,
    branch_id: int,
    product_ids: list[int],
) -> dict[int, Stock]:
    stock_rows = list(
        db.scalars(
            select(Stock)
            .where(
                Stock.branch_id == branch_id,
                Stock.product_id.in_(product_ids),
            )
            .order_by(Stock.product_id)
            .with_for_update()
        ).all()
    )
    stock_by_product = {stock.product_id: stock for stock in stock_rows}
    missing_ids = sorted(set(product_ids) - set(stock_by_product))
    if missing_ids:
        raise APIError(
            404,
            f"stock not found for product: {missing_ids[0]}",
            "STOCK_NOT_FOUND",
        )
    return stock_by_product


def _deduct_stock_for_items(
    db: Session,
    *,
    branch_id: int,
    order_id: int,
    items: list[OrderItemCreate],
) -> None:
    product_ids = sorted(item.product_id for item in items)
    stock_by_product = _locked_stock_by_product_or_error(db, branch_id, product_ids)

    for item in items:
        stock = stock_by_product[item.product_id]
        if stock.quantity < item.quantity:
            raise APIError(
                409,
                f"insufficient stock for product: {item.product_id}",
                "INSUFFICIENT_STOCK",
            )

    for item in items:
        stock = stock_by_product[item.product_id]
        old_quantity = stock.quantity
        stock.quantity -= item.quantity
        stock.version += 1

        db.add(
            AuditLog(
                entity_type="order",
                product_id=item.product_id,
                branch_id=branch_id,
                old_quantity=old_quantity,
                new_quantity=stock.quantity,
                delta=-item.quantity,
                note=f"order {order_id} confirmed",
            )
        )


def _get_order_for_response(db: Session, order_id: int) -> Order:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
    )
    if order is None:
        raise APIError(404, "order not found", "ORDER_NOT_FOUND")
    return order


def _create_order_atomic(db: Session, payload: OrderCreate) -> Order:
    product_ids = sorted(item.product_id for item in payload.items)

    with db.begin():
        _branch_or_404(db, payload.branch_id)
        products_by_id = _products_by_id_or_error(db, product_ids)

        order = Order(
            customer_name=payload.customer_name,
            customer_phone=payload.customer_phone,
            branch_id=payload.branch_id,
            status=(
                OrderStatus.confirmed.value
                if payload.confirm
                else OrderStatus.pending.value
            ),
        )
        db.add(order)
        db.flush()

        order_items = [
            OrderItem(
                order=order,
                product_id=item.product_id,
                quantity=item.quantity,
                rate_at_order=Decimal(products_by_id[item.product_id].making_charges),
            )
            for item in payload.items
        ]
        db.add_all(order_items)

        if payload.confirm:
            _deduct_stock_for_items(
                db,
                branch_id=payload.branch_id,
                order_id=order.id,
                items=payload.items,
            )

    return _get_order_for_response(db, order.id)


@router.post(
    "",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_order_requests)],
)
def create_order(payload: OrderCreate, db: Session = Depends(get_db)) -> Order:
    return _create_order_atomic(db, payload)


def _process_bulk_order(index: int, payload: OrderCreate) -> BulkOrderResult:
    worker_name = threading.current_thread().name
    logger.info("bulk order worker %s processing index %s", worker_name, index)

    db = SessionLocal()
    try:
        order = _create_order_atomic(db, payload)
        return BulkOrderResult(index=index, status="created", order_id=order.id)
    except APIError as exc:
        return BulkOrderResult(
            index=index,
            status="failed",
            error=exc.error,
            code=exc.code,
        )
    except Exception:
        logger.exception("bulk order worker %s failed index %s", worker_name, index)
        return BulkOrderResult(
            index=index,
            status="failed",
            error="unexpected error while processing order",
            code="INTERNAL_ERROR",
        )
    finally:
        db.close()


@router.post(
    "/bulk",
    response_model=BulkOrdersResponse,
    dependencies=[Depends(rate_limit_order_requests)],
)
def create_bulk_orders(payload: BulkOrdersRequest) -> BulkOrdersResponse:
    worker_count = max(1, min(settings.bulk_worker_count, len(payload.orders)))

    results: list[BulkOrderResult] = []
    with ThreadPoolExecutor(
        max_workers=worker_count,
        thread_name_prefix="bulk-order-worker",
    ) as executor:
        futures = [
            executor.submit(_process_bulk_order, index, order_payload)
            for index, order_payload in enumerate(payload.orders)
        ]
        for future in as_completed(futures):
            results.append(future.result())

    results.sort(key=lambda result: result.index)
    succeeded = sum(1 for result in results if result.status == "created")

    return BulkOrdersResponse(
        total=len(payload.orders),
        succeeded=succeeded,
        failed=len(payload.orders) - succeeded,
        results=results,
    )


@router.get("", response_model=list[OrderRead])
def list_orders(
    customer_phone: str | None = Query(default=None),
    status_filter: OrderStatus | None = Query(default=None, alias="status"),
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
    db: Session = Depends(get_db),
) -> list[Order]:
    query = (
        select(Order)
        .options(selectinload(Order.items))
        .order_by(Order.order_date.desc(), Order.id.desc())
    )

    if customer_phone is not None:
        query = query.where(Order.customer_phone == customer_phone)
    if status_filter is not None:
        query = query.where(Order.status == status_filter.value)
    if from_date is not None:
        query = query.where(Order.order_date >= from_date)
    if to_date is not None:
        query = query.where(Order.order_date <= to_date)

    return list(db.scalars(query).all())


@router.get("/{order_id}", response_model=OrderRead)
def get_order(order_id: int, db: Session = Depends(get_db)) -> Order:
    return _get_order_for_response(db, order_id)


@router.patch("/{order_id}/status", response_model=OrderRead)
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
) -> Order:
    target_status = payload.status.value

    with db.begin():
        order = db.scalar(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise APIError(404, "order not found", "ORDER_NOT_FOUND")

        current_status = _status_value(order.status)
        if current_status == target_status:
            return _get_order_for_response(db, order_id)

        if target_status not in ALLOWED_STATUS_TRANSITIONS[current_status]:
            raise APIError(
                409,
                f"cannot transition order from {current_status} to {target_status}",
                "INVALID_STATUS_TRANSITION",
            )

        if current_status == OrderStatus.pending.value and target_status == OrderStatus.confirmed.value:
            order_items = list(
                db.scalars(
                    select(OrderItem)
                    .where(OrderItem.order_id == order_id)
                    .order_by(OrderItem.product_id)
                ).all()
            )
            deduction_items = [
                OrderItemCreate(product_id=item.product_id, quantity=item.quantity)
                for item in order_items
            ]
            _deduct_stock_for_items(
                db,
                branch_id=order.branch_id,
                order_id=order.id,
                items=deduction_items,
            )

        order.status = target_status

    return _get_order_for_response(db, order_id)
