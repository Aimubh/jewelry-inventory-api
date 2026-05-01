from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Branch, Product, Stock
from app.db.session import get_db
from app.errors import APIError
from app.schemas.stock import StockCreate, StockRead, StockTransferRequest, StockTransferResponse


router = APIRouter(prefix="/stock", tags=["stock"])


def _active_product_or_404(db: Session, product_id: int) -> Product:
    product = db.scalar(
        select(Product).where(
            Product.id == product_id,
            Product.is_deleted.is_(False),
        )
    )
    if product is None:
        raise APIError(404, "product not found", "PRODUCT_NOT_FOUND")
    return product


def _branch_or_404(db: Session, branch_id: int) -> Branch:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise APIError(404, "branch not found", "BRANCH_NOT_FOUND")
    return branch


@router.post("", response_model=StockRead, status_code=status.HTTP_201_CREATED)
def create_stock(payload: StockCreate, db: Session = Depends(get_db)) -> Stock:
    _active_product_or_404(db, payload.product_id)
    _branch_or_404(db, payload.branch_id)

    existing_stock = db.scalar(
        select(Stock).where(
            Stock.product_id == payload.product_id,
            Stock.branch_id == payload.branch_id,
        )
    )
    if existing_stock is not None:
        raise APIError(
            409,
            "stock already exists for this product and branch",
            "STOCK_ALREADY_EXISTS",
        )

    stock = Stock(
        product_id=payload.product_id,
        branch_id=payload.branch_id,
        quantity=payload.quantity,
        low_stock_threshold=payload.low_stock_threshold,
    )
    db.add(stock)
    db.add(
        AuditLog(
            entity_type="stock_create",
            product_id=payload.product_id,
            branch_id=payload.branch_id,
            old_quantity=0,
            new_quantity=payload.quantity,
            delta=payload.quantity,
            note="initial stock created",
        )
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409,
            "stock already exists for this product and branch",
            "STOCK_ALREADY_EXISTS",
        ) from exc

    db.refresh(stock)
    return stock


@router.get("", response_model=list[StockRead])
def list_stock(
    branch_id: int | None = Query(default=None, ge=1),
    low_stock: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[Stock]:
    query = (
        select(Stock)
        .join(Product, Product.id == Stock.product_id)
        .where(Product.is_deleted.is_(False))
        .order_by(Stock.branch_id, Stock.product_id)
    )

    if branch_id is not None:
        query = query.where(Stock.branch_id == branch_id)
    if low_stock:
        query = query.where(Stock.quantity <= Stock.low_stock_threshold)

    return list(db.scalars(query).all())


@router.post("/transfer", response_model=StockTransferResponse)
def transfer_stock(
    payload: StockTransferRequest,
    db: Session = Depends(get_db),
) -> StockTransferResponse:
    locked_branch_ids = sorted([payload.from_branch_id, payload.to_branch_id])

    with db.begin():
        _active_product_or_404(db, payload.product_id)
        _branch_or_404(db, payload.from_branch_id)
        _branch_or_404(db, payload.to_branch_id)

        stock_rows = list(
            db.scalars(
                select(Stock)
                .where(
                    Stock.product_id == payload.product_id,
                    Stock.branch_id.in_(locked_branch_ids),
                )
                .order_by(Stock.branch_id)
                .with_for_update()
            ).all()
        )

        stock_by_branch = {stock.branch_id: stock for stock in stock_rows}
        source_stock = stock_by_branch.get(payload.from_branch_id)
        destination_stock = stock_by_branch.get(payload.to_branch_id)

        if source_stock is None:
            raise APIError(404, "source stock not found", "STOCK_NOT_FOUND")
        if destination_stock is None:
            raise APIError(404, "destination stock not found", "STOCK_NOT_FOUND")
        if source_stock.quantity < payload.quantity:
            raise APIError(409, "insufficient stock for transfer", "INSUFFICIENT_STOCK")

        source_old_quantity = source_stock.quantity
        destination_old_quantity = destination_stock.quantity

        source_stock.quantity -= payload.quantity
        source_stock.version += 1
        destination_stock.quantity += payload.quantity
        destination_stock.version += 1

        db.add_all(
            [
                AuditLog(
                    entity_type="stock_transfer",
                    product_id=payload.product_id,
                    branch_id=payload.from_branch_id,
                    old_quantity=source_old_quantity,
                    new_quantity=source_stock.quantity,
                    delta=-payload.quantity,
                    note=f"transfer to branch {payload.to_branch_id}",
                ),
                AuditLog(
                    entity_type="stock_transfer",
                    product_id=payload.product_id,
                    branch_id=payload.to_branch_id,
                    old_quantity=destination_old_quantity,
                    new_quantity=destination_stock.quantity,
                    delta=payload.quantity,
                    note=f"transfer from branch {payload.from_branch_id}",
                ),
            ]
        )

    return StockTransferResponse(
        product_id=payload.product_id,
        from_branch_id=payload.from_branch_id,
        to_branch_id=payload.to_branch_id,
        quantity=payload.quantity,
        source_stock=StockRead.model_validate(source_stock),
        destination_stock=StockRead.model_validate(destination_stock),
    )
