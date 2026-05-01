from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT_DIR))

from app.db.models import AuditLog, Branch, Order, OrderStatus, Product, Stock
from app.db.session import SessionLocal
from app.routers.orders import _create_order_atomic
from app.schemas.orders import OrderCreate, OrderItemCreate


BRANCHES = [
    {"name": "Seed Central", "city": "Bengaluru"},
    {"name": "Seed Airport", "city": "Bengaluru"},
]

PRODUCTS = [
    ("Seed Gold Ring 22K", "ring", "gold", "22K", "8.500", "8.100", "2500.00"),
    ("Seed Silver Ring 925", "ring", "silver", "925", "5.200", "4.900", "800.00"),
    ("Seed Platinum Band 950", "ring", "platinum", "950", "6.000", "5.700", "4200.00"),
    ("Seed Gold Necklace 18K", "necklace", "gold", "18K", "35.000", "33.800", "12500.00"),
    ("Seed Silver Chain 925", "chain", "silver", "925", "18.000", "17.400", "1600.00"),
    ("Seed Gold Chain 22K", "chain", "gold", "22K", "22.000", "21.100", "5800.00"),
    ("Seed Diamond Pendant 18K", "pendant", "diamond", "18K", "4.500", "4.100", "18000.00"),
    ("Seed Gold Bangle 22K", "bangle", "gold", "22K", "28.000", "27.200", "7500.00"),
    ("Seed Silver Bracelet 925", "bracelet", "silver", "925", "14.000", "13.600", "1400.00"),
    ("Seed Diamond Earrings 18K", "earrings", "diamond", "18K", "7.000", "6.500", "22000.00"),
]


def get_or_create_branch(branch_data: dict[str, str]) -> Branch:
    with SessionLocal() as db:
        branch = db.scalar(select(Branch).where(Branch.name == branch_data["name"]))
        if branch is not None:
            return branch

        branch = Branch(**branch_data)
        db.add(branch)
        db.commit()
        db.refresh(branch)
        return branch


def get_or_create_product(product_data: tuple[str, str, str, str, str, str, str]) -> Product:
    name, category, metal_type, purity, gross_weight, net_weight, making_charges = product_data
    with SessionLocal() as db:
        product = db.scalar(select(Product).where(Product.name == name))
        if product is not None:
            if product.is_deleted:
                product.is_deleted = False
                product.version += 1
                db.commit()
                db.refresh(product)
            return product

        product = Product(
            name=name,
            category=category,
            metal_type=metal_type,
            purity=purity,
            gross_weight=Decimal(gross_weight),
            net_weight=Decimal(net_weight),
            making_charges=Decimal(making_charges),
        )
        db.add(product)
        db.commit()
        db.refresh(product)
        return product


def upsert_stock(product: Product, branch: Branch, quantity: int) -> None:
    with SessionLocal() as db:
        with db.begin():
            stock = db.scalar(
                select(Stock).where(
                    Stock.product_id == product.id,
                    Stock.branch_id == branch.id,
                )
            )

            if stock is None:
                stock = Stock(
                    product_id=product.id,
                    branch_id=branch.id,
                    quantity=quantity,
                    low_stock_threshold=3,
                )
                db.add(stock)
                db.add(
                    AuditLog(
                        entity_type="stock_create",
                        product_id=product.id,
                        branch_id=branch.id,
                        old_quantity=0,
                        new_quantity=quantity,
                        delta=quantity,
                        note="seed initial stock",
                    )
                )
                return

            if stock.quantity != quantity:
                old_quantity = stock.quantity
                stock.quantity = quantity
                stock.version += 1
                db.add(
                    AuditLog(
                        entity_type="stock_seed_adjust",
                        product_id=product.id,
                        branch_id=branch.id,
                        old_quantity=old_quantity,
                        new_quantity=quantity,
                        delta=quantity - old_quantity,
                        note="seed stock adjusted",
                    )
                )


def ensure_order(payload: OrderCreate, final_status: OrderStatus) -> int:
    with SessionLocal() as db:
        existing_order = db.scalar(
            select(Order).where(Order.customer_phone == payload.customer_phone)
        )
        if existing_order is not None:
            return existing_order.id

    with SessionLocal() as db:
        order = _create_order_atomic(db, payload)
        order_id = order.id

    if final_status == OrderStatus.delivered:
        with SessionLocal() as db:
            with db.begin():
                order = db.get(Order, order_id)
                if order is not None:
                    order.status = OrderStatus.delivered.value

    return order_id


def main() -> None:
    branches = [get_or_create_branch(branch_data) for branch_data in BRANCHES]
    products = [get_or_create_product(product_data) for product_data in PRODUCTS]

    for product_index, product in enumerate(products):
        for branch_index, branch in enumerate(branches):
            upsert_stock(product, branch, quantity=5 + ((product_index + branch_index) % 6))

    seed_orders = [
        (
            OrderCreate(
                customer_name="Seed Pending Customer",
                customer_phone="7000000001",
                branch_id=branches[0].id,
                confirm=False,
                items=[OrderItemCreate(product_id=products[0].id, quantity=1)],
            ),
            OrderStatus.pending,
        ),
        (
            OrderCreate(
                customer_name="Seed Confirmed Customer",
                customer_phone="7000000002",
                branch_id=branches[0].id,
                items=[OrderItemCreate(product_id=products[1].id, quantity=1)],
            ),
            OrderStatus.confirmed,
        ),
        (
            OrderCreate(
                customer_name="Seed Delivered Customer",
                customer_phone="7000000003",
                branch_id=branches[1].id,
                items=[OrderItemCreate(product_id=products[2].id, quantity=1)],
            ),
            OrderStatus.delivered,
        ),
    ]
    order_ids = [ensure_order(payload, final_status) for payload, final_status in seed_orders]

    print("Seed complete")
    print(f"branches: {len(branches)}")
    print(f"products: {len(products)}")
    print(f"stock rows touched: {len(branches) * len(products)}")
    print(f"sample orders: {order_ids}")


if __name__ == "__main__":
    main()
