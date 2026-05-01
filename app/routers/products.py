from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Product
from app.db.session import get_db
from app.errors import APIError
from app.schemas.products import (
    MetalType,
    ProductCategory,
    ProductCreate,
    ProductRead,
    ProductUpdate,
    Purity,
)


router = APIRouter(prefix="/products", tags=["products"])


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _product_or_404(db: Session, product_id: int) -> Product:
    product = db.scalar(
        select(Product).where(
            Product.id == product_id,
            Product.is_deleted.is_(False),
        )
    )
    if product is None:
        raise APIError(404, "product not found", "PRODUCT_NOT_FOUND")
    return product


@router.post("", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreate, db: Session = Depends(get_db)) -> Product:
    product = Product(
        name=payload.name,
        category=payload.category.value,
        metal_type=payload.metal_type.value,
        purity=payload.purity.value,
        gross_weight=payload.gross_weight,
        net_weight=payload.net_weight,
        making_charges=payload.making_charges,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.get("", response_model=list[ProductRead])
def list_products(
    category: ProductCategory | None = Query(default=None),
    metal_type: MetalType | None = Query(default=None),
    purity: Purity | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Product]:
    query = select(Product).where(Product.is_deleted.is_(False)).order_by(Product.id)

    if category is not None:
        query = query.where(Product.category == category.value)
    if metal_type is not None:
        query = query.where(Product.metal_type == metal_type.value)
    if purity is not None:
        query = query.where(Product.purity == purity.value)

    return list(db.scalars(query).all())


@router.put("/{product_id}", response_model=ProductRead)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
) -> Product:
    product = _product_or_404(db, product_id)

    if product.version != payload.version:
        raise APIError(
            409,
            "product was updated by another request",
            "VERSION_CONFLICT",
        )

    updates = payload.model_dump(exclude={"version"}, exclude_unset=True)
    if not updates:
        raise APIError(400, "no product fields supplied for update", "VALIDATION_ERROR")

    final_gross_weight = updates.get("gross_weight", product.gross_weight)
    final_net_weight = updates.get("net_weight", product.net_weight)
    if final_net_weight > final_gross_weight:
        raise APIError(
            422,
            "net_weight must be less than or equal to gross_weight",
            "VALIDATION_ERROR",
        )

    for field, value in updates.items():
        setattr(product, field, _enum_value(value))
    product.version += 1

    db.commit()
    db.refresh(product)
    return product


@router.delete("/{product_id}", response_model=ProductRead)
def delete_product(product_id: int, db: Session = Depends(get_db)) -> Product:
    product = _product_or_404(db, product_id)
    product.is_deleted = True
    product.version += 1

    db.commit()
    db.refresh(product)
    return product
