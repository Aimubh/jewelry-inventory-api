# Jewelry Inventory API - Complete Project Explanation

## 1. Purpose Of This Document

This document explains the Jewelry Inventory API project step by step. It is written so you can understand what was built, why each file exists, how the backend connects to PostgreSQL, how tables were created, how requests move through the application, and how the important concurrency logic works.

The project is a REST API backend for a jewelry inventory and order management system. It has no frontend. The API manages products, branches, stock, stock transfers, customer orders, bulk orders, reports, audit logs, and rate limiting.

The main goal of the project is correctness under concurrent requests. In simple terms, if many people order the same product at the same time, the API must not sell more quantity than exists in stock.

## 2. Technology Choices

### 2.1 FastAPI

FastAPI is used for the backend API.

Why FastAPI was used:

- It is quick to build REST APIs.
- It automatically generates Swagger documentation at `/docs`.
- It works well with Pydantic request and response schemas.
- It has dependency injection through `Depends`, which is useful for database sessions and rate limiting.

Important function used:

```python
app = FastAPI(title="Jewelry Inventory API")
```

This creates the FastAPI application object. All routers and routes are attached to this `app`.

### 2.2 PostgreSQL

PostgreSQL is used as the database.

Why PostgreSQL was used:

- The task needs real transactions.
- The task needs row-level locking with `SELECT ... FOR UPDATE`.
- It has strong data integrity features like foreign keys, constraints, and unique indexes.
- It is a good fit for inventory systems where stock quantity must never go negative.

### 2.3 SQLAlchemy

SQLAlchemy is used as the ORM and database toolkit.

Why SQLAlchemy was used:

- It lets us define database tables as Python classes.
- It supports transactions.
- It supports `with_for_update()` for row locks.
- It works cleanly with Alembic for migrations.

### 2.4 Alembic

Alembic is used for database migrations.

Why Alembic was used:

- It creates database tables from SQLAlchemy models.
- It keeps schema changes versioned.
- It gives a repeatable setup command: `alembic upgrade head`.

### 2.5 Pydantic

Pydantic is used for request and response validation.

Why Pydantic was used:

- It validates JSON request bodies.
- It gives clean error messages.
- It allows enum values, min/max validation, decimal validation, and custom validators.

## 3. Project Structure

The project is organized like this:

```text
jewelry-inventory-api/
  app/
    config.py
    errors.py
    main.py
    db/
      models.py
      session.py
    routers/
      branches.py
      orders.py
      products.py
      reports.py
      stock.py
    schemas/
      branches.py
      orders.py
      products.py
      reports.py
      stock.py
    services/
      rate_limiter.py
  alembic/
    env.py
    versions/
      1b57228e9f8d_create_initial_schema.py
  scripts/
    seed.py
    concurrency_test.py
  .env.example
  .gitignore
  README.md
  requirements.txt
```

Important idea:

- `app/db/models.py` defines database tables.
- `app/db/session.py` connects the backend to the database.
- `app/schemas/` defines request and response shapes.
- `app/routers/` defines API endpoints.
- `app/services/` contains reusable service logic.
- `scripts/` contains helper scripts for seed data and concurrency testing.
- `alembic/` contains database migration logic.

## 4. Environment Configuration

The `.env` file stores configuration values:

```env
DATABASE_URL=postgresql+psycopg://postgres:123@localhost:5432/jewelry_inventory
PORT=8000
BULK_WORKER_COUNT=5
RATE_LIMIT_RPS=10
```

The real `.env` is ignored by Git because it may contain secrets. The project includes `.env.example` so another developer knows what variables are needed.

### 4.1 `app/config.py`

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str
    port: int = 8000
    bulk_worker_count: int = 5
    rate_limit_rps: int = 10


settings = Settings()
```

What this does:

- `BaseSettings` reads environment variables.
- `SettingsConfigDict(env_file=".env")` tells Pydantic to read values from `.env`.
- `database_url` is required because the app cannot connect to the database without it.
- `port`, `bulk_worker_count`, and `rate_limit_rps` have default values.
- `settings = Settings()` creates one settings object used by the whole app.

Why this method was used:

- It avoids hardcoding database settings in multiple files.
- It keeps sensitive values outside the code.
- It gives typed configuration values, for example `port` is an integer.

## 5. Database Connection

The backend connects to PostgreSQL through `app/db/session.py`.

```python
engine = create_engine(settings.database_url, pool_pre_ping=True)
```

What `create_engine` does:

- It creates the central SQLAlchemy database engine.
- The engine knows how to connect to PostgreSQL using `DATABASE_URL`.
- `pool_pre_ping=True` checks connections before using them. This helps avoid errors if a database connection became stale.

Why `create_engine` was used:

- SQLAlchemy needs an engine for all database communication.
- It manages connection pooling.
- It supports PostgreSQL through the `postgresql+psycopg` driver.

```python
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
)
```

What `sessionmaker` does:

- It creates database sessions.
- A session is the unit used to query, add, update, delete, commit, and rollback.

Why these options were used:

- `autocommit=False`: we want explicit commits so transactions are controlled.
- `autoflush=False`: we avoid automatic flush surprises and flush manually when needed.
- `bind=engine`: this connects sessions to the PostgreSQL engine.
- `expire_on_commit=False`: after committing, returned objects keep their loaded values. This is useful when returning API responses after transactions.

```python
def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

What `get_db` does:

- It creates a database session for one request.
- It yields that session to the endpoint.
- It always closes the session after the request.

Why `yield` was used:

- FastAPI dependencies can use `yield` for setup and cleanup.
- Code before `yield` runs before the endpoint.
- Code after `yield` runs after the endpoint.
- This guarantees `db.close()` happens even if an error occurs.

How endpoints receive the database:

```python
def create_product(payload: ProductCreate, db: Session = Depends(get_db)):
```

`Depends(get_db)` tells FastAPI to call `get_db` and inject the session into the endpoint.

## 6. Database Models And Tables

All tables are defined in `app/db/models.py`.

### 6.1 Base Class

```python
class Base(DeclarativeBase):
    pass
```

This is the base class for all SQLAlchemy models. Every table class inherits from `Base`.

Why it is needed:

- Alembic reads `Base.metadata` to know which tables should exist.
- SQLAlchemy uses this metadata to map Python classes to database tables.

### 6.2 `branches` Table

Model:

```python
class Branch(Base):
    __tablename__ = "branches"
```

Fields:

- `id`: primary key.
- `name`: branch name.
- `city`: branch city.
- `created_at`: database timestamp.

Relationships:

- `stock_items`: all stock rows for this branch.
- `orders`: all orders placed at this branch.

Why relationships were used:

- They help SQLAlchemy understand how tables connect.
- They make it possible to load related data cleanly when needed.

### 6.3 `products` Table

Important fields:

- `id`
- `name`
- `category`
- `metal_type`
- `purity`
- `gross_weight`
- `net_weight`
- `making_charges`
- `is_deleted`
- `version`
- `created_at`
- `updated_at`

Why `is_deleted` was used:

- Products are soft deleted.
- Old orders still need to reference products.
- Hard deleting products would break historical order data.

Why `version` was used:

- It supports optimistic locking for product updates.
- If two users edit the same product, the API can reject the older update.

Why `Numeric` was used for weights and money:

- Jewelry weights and charges need decimal precision.
- `float` can cause rounding errors.
- `Decimal` plus SQLAlchemy `Numeric` is safer for financial or precision values.

Constraints:

- `gross_weight >= 0`
- `net_weight >= 0`
- `making_charges >= 0`

Why constraints were added:

- The database should reject impossible data even if application validation is bypassed.

### 6.4 `stock` Table

Important fields:

- `product_id`: foreign key to `products`.
- `branch_id`: foreign key to `branches`.
- `quantity`: available quantity.
- `low_stock_threshold`: used for low stock filtering.
- `version`: supports optimistic updates if needed.

Important constraint:

```python
UniqueConstraint("product_id", "branch_id", name="uq_stock_product_branch")
```

Why this was added:

- One product should have only one stock row per branch.
- Without this, the same product and branch could have multiple rows and quantity calculations would become wrong.

Important check:

```python
CheckConstraint("quantity >= 0")
```

Why this was added:

- Stock quantity must never become negative.
- This gives database-level protection.

### 6.5 `orders` Table

Important fields:

- `customer_name`
- `customer_phone`
- `branch_id`
- `order_date`
- `status`
- `created_at`

Statuses:

- `pending`
- `confirmed`
- `delivered`
- `failed`

Why status is constrained:

- The database should only allow valid order statuses.

### 6.6 `order_items` Table

Important fields:

- `order_id`
- `product_id`
- `quantity`
- `rate_at_order`

Why `rate_at_order` exists:

- Product making charges can change later.
- Old orders should keep the rate that was used when the order was placed.

### 6.7 `audit_logs` Table

Important fields:

- `entity_type`
- `product_id`
- `branch_id`
- `old_quantity`
- `new_quantity`
- `delta`
- `note`
- `created_at`

Why audit logs were added:

- Every stock change needs a trace.
- The evaluator can verify that stock mutations are recorded.
- Audit logs are written in the same transaction as the stock change.

## 7. How Tables Were Added To PostgreSQL

The tables were not manually created in pgAdmin. They were created using Alembic migrations.

### 7.1 Alembic Initialization

Alembic was initialized with:

```powershell
.\.venv\Scripts\alembic.exe init alembic
```

This created:

- `alembic.ini`
- `alembic/env.py`
- `alembic/versions/`

### 7.2 Connecting Alembic To The App Models

In `alembic/env.py`, the app settings and SQLAlchemy metadata are imported:

```python
from app.config import settings
from app.db.models import Base

config.set_main_option("sqlalchemy.url", settings.database_url)
target_metadata = Base.metadata
```

What this does:

- `settings.database_url` gives Alembic the same database URL as the app.
- `Base.metadata` tells Alembic what tables exist in the SQLAlchemy models.

Why this was done:

- The app and migration tool use the same database connection.
- We avoid writing the database URL twice.
- Alembic can compare models to the database and generate table creation code.

### 7.3 Creating The Initial Migration

The migration was created with:

```powershell
.\.venv\Scripts\alembic.exe revision --autogenerate -m "create initial schema"
```

This generated:

```text
alembic/versions/1b57228e9f8d_create_initial_schema.py
```

Why `--autogenerate` was used:

- Alembic inspected `Base.metadata`.
- It detected the tables and constraints from `models.py`.
- It produced migration code automatically.

### 7.4 Applying The Migration

The tables were created in PostgreSQL with:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

What `upgrade head` means:

- Apply all migrations up to the latest version.
- In this project, it created all required tables.

Tables created:

- `branches`
- `products`
- `stock`
- `orders`
- `order_items`
- `audit_logs`
- `alembic_version`

`alembic_version` is used by Alembic to remember which migration is applied.

## 8. Main Application File

File: `app/main.py`

```python
app = FastAPI(title="Jewelry Inventory API")
register_error_handlers(app)
app.include_router(branches.router)
app.include_router(orders.router)
app.include_router(products.router)
app.include_router(reports.router)
app.include_router(stock.router)
```

What this does:

- Creates the FastAPI app.
- Registers custom error handlers.
- Adds all endpoint groups.

Why `include_router` was used:

- It keeps each feature in its own file.
- Product code stays in `products.py`.
- Order code stays in `orders.py`.
- Stock code stays in `stock.py`.
- This makes the project easier to read and maintain.

Root endpoint:

```python
@app.get("/")
def read_root():
```

This confirms the API is running.

Health endpoint:

```python
@app.get("/health")
def health_check():
```

This is used to check if the server is alive.

## 9. Error Handling

File: `app/errors.py`

The project uses a custom exception:

```python
class APIError(Exception):
```

Why this was created:

- The task requires consistent error responses.
- Instead of returning different shapes from different endpoints, we raise `APIError`.

Response shape:

```json
{
  "error": "human readable message",
  "code": "MACHINE_READABLE_CODE"
}
```

Important function:

```python
async def api_error_handler(_: Request, exc: APIError) -> JSONResponse:
```

What it does:

- Converts `APIError` into a JSON HTTP response.
- Uses the status code, error message, code, and optional headers from the exception.

Validation handler:

```python
async def validation_error_handler(...)
```

What it does:

- Converts FastAPI validation errors into the required project shape.
- Adds field-level information under `fields`.

Why `jsonable_encoder` was used:

- Some validation error values are not directly JSON serializable.
- `jsonable_encoder` converts them into JSON-safe data.

## 10. Product API

File: `app/routers/products.py`

Endpoints:

- `POST /products`
- `GET /products`
- `PUT /products/{product_id}`
- `DELETE /products/{product_id}`

### 10.1 Product Schemas

File: `app/schemas/products.py`

Enums:

- `ProductCategory`
- `MetalType`
- `Purity`

Why enums were used:

- They restrict input to allowed values.
- They prevent invalid categories like `abc`.

Important Pydantic field:

```python
gross_weight: Decimal = Field(ge=0, max_digits=10, decimal_places=3)
```

Why `Field` was used:

- It validates numeric ranges.
- It controls decimal precision.

Important validator:

```python
@model_validator(mode="after")
def validate_weights(...)
```

Why it was used:

- Field validation alone cannot compare `net_weight` and `gross_weight`.
- The model validator checks that `net_weight <= gross_weight`.

### 10.2 Creating Products

Function:

```python
def create_product(payload: ProductCreate, db: Session = Depends(get_db)) -> Product:
```

Flow:

1. FastAPI validates JSON into `ProductCreate`.
2. `Depends(get_db)` gives a database session.
3. A `Product` model object is created.
4. `db.add(product)` stages it for insertion.
5. `db.commit()` writes it to PostgreSQL.
6. `db.refresh(product)` loads generated fields like `id` and timestamps.
7. The product is returned.

Why `db.refresh` was used:

- The database creates fields like `id`, `created_at`, and `updated_at`.
- Refresh loads those values back into the Python object.

### 10.3 Listing Products

Function:

```python
def list_products(...)
```

It supports filters:

- `category`
- `metal_type`
- `purity`

Important condition:

```python
Product.is_deleted.is_(False)
```

Why this was used:

- Soft-deleted products should not appear in normal product lists.

### 10.4 Updating Products

Function:

```python
def update_product(...)
```

Important line:

```python
if product.version != payload.version:
```

Why this was used:

- It prevents lost updates.
- If another request changed the product first, the version number is different.
- The API returns `VERSION_CONFLICT`.

### 10.5 Soft Delete

Function:

```python
def delete_product(...)
```

It sets:

```python
product.is_deleted = True
```

Why soft delete was used:

- Old orders can still reference the product.
- We do not destroy historical data.

## 11. Branch API

File: `app/routers/branches.py`

Endpoints:

- `POST /branches`
- `GET /branches`

The branch API is simple because branches are supporting data for stock and orders.

Creating a branch uses:

```python
db.add(branch)
db.commit()
db.refresh(branch)
```

Listing uses:

```python
select(Branch).order_by(Branch.id)
```

Why `order_by` was used:

- It makes results predictable.

## 12. Stock API

File: `app/routers/stock.py`

Endpoints:

- `POST /stock`
- `GET /stock`
- `POST /stock/transfer`

### 12.1 Creating Stock

Function:

```python
def create_stock(payload: StockCreate, db: Session = Depends(get_db)) -> Stock:
```

Flow:

1. Validate product exists and is not deleted.
2. Validate branch exists.
3. Check if stock already exists for that product and branch.
4. Create a `Stock` row.
5. Create an `AuditLog` row with `entity_type="stock_create"`.
6. Commit both rows together.
7. Refresh and return the stock row.

Why product and branch are checked first:

- It gives clearer API errors.
- It avoids foreign key errors leaking as database errors.

Why `IntegrityError` is caught:

- Even if two requests try to create the same stock row at the same time, the unique constraint may reject one.
- Catching `IntegrityError` lets us return `STOCK_ALREADY_EXISTS`.

### 12.2 Listing Stock

Function:

```python
def list_stock(...)
```

Filters:

- `branch_id`
- `low_stock=true`

Important join:

```python
join(Product, Product.id == Stock.product_id)
```

Why this was used:

- We only want stock for active products.
- The query checks `Product.is_deleted.is_(False)`.

### 12.3 Stock Transfer

Function:

```python
def transfer_stock(...)
```

This is one of the most important parts of the project.

Problem:

- One request can transfer product from branch A to branch B.
- Another request can transfer the same product from branch B to branch A.
- If each request locks a different branch first, a deadlock can happen.

Solution:

```python
locked_branch_ids = sorted([payload.from_branch_id, payload.to_branch_id])
```

Why sorting was used:

- Every transfer locks rows in the same branch order.
- This prevents opposite lock ordering.
- It reduces deadlock risk.

Important transaction:

```python
with db.begin():
```

Why `db.begin()` was used:

- All stock changes and audit logs happen in one transaction.
- If any check fails, everything rolls back.

Important lock:

```python
.with_for_update()
```

What it does:

- It creates `SELECT ... FOR UPDATE`.
- PostgreSQL locks the selected stock rows.
- Other transactions must wait before changing those rows.

Transfer flow:

1. Start transaction.
2. Validate product exists.
3. Validate both branches exist.
4. Lock both stock rows in sorted branch order.
5. Check source stock exists.
6. Check destination stock exists.
7. Check source quantity is enough.
8. Deduct source quantity.
9. Add destination quantity.
10. Increment both stock versions.
11. Add two audit log rows.
12. Commit transaction.

Why two audit logs were created:

- One log records the source branch quantity decrease.
- One log records the destination branch quantity increase.

## 13. Order API

File: `app/routers/orders.py`

Endpoints:

- `POST /orders`
- `POST /orders/bulk`
- `GET /orders`
- `GET /orders/{order_id}`
- `PATCH /orders/{order_id}/status`

### 13.1 Order Schemas

File: `app/schemas/orders.py`

Important schema:

```python
class OrderCreate(BaseModel):
```

Fields:

- `customer_name`
- `customer_phone`
- `branch_id`
- `items`
- `confirm`

Why `confirm=True` by default:

- Normal order creation immediately confirms and deducts stock.
- The project also supports pending orders by sending `confirm: false`.

Important validator:

```python
@field_validator("items")
def merge_duplicate_products(...)
```

Why duplicate items are merged:

- If a request sends the same product twice, the stock should be checked against the total quantity.
- This avoids accidentally checking each line separately and creating confusing results.

### 13.2 Atomic Order Creation

Function:

```python
def _create_order_atomic(db: Session, payload: OrderCreate) -> Order:
```

Why this helper was created:

- Single order creation and bulk order creation need the same transaction-safe behavior.
- Reusing one helper avoids duplicated logic.
- Both paths use the same oversell prevention.

Flow:

1. Sort product IDs.
2. Start transaction with `db.begin()`.
3. Validate branch.
4. Validate products.
5. Create the order.
6. Call `db.flush()` to get the new order ID before commit.
7. Create order items.
8. If `confirm=True`, deduct stock.
9. Commit transaction.
10. Reload and return the order with items.

Why `db.flush()` was used:

- The order needs an ID before audit logs are written.
- `flush()` sends pending SQL to the database but does not commit yet.
- If later steps fail, the transaction still rolls back.

### 13.3 Stock Deduction For Orders

Function:

```python
def _deduct_stock_for_items(...)
```

This is where oversell prevention happens.

It calls:

```python
_locked_stock_by_product_or_error(...)
```

Important lock:

```python
.order_by(Stock.product_id).with_for_update()
```

Why product ID ordering was used:

- If an order contains multiple products, all requests lock stock rows in the same order.
- This reduces deadlock risk.

Why `with_for_update()` was used:

- It locks the stock rows while the transaction checks and deducts quantity.
- Concurrent orders for the same stock must wait.
- This prevents two requests from seeing the same stock quantity and both deducting it.

Deduction flow:

1. Lock required stock rows.
2. Check every requested quantity first.
3. If any product is short, raise `INSUFFICIENT_STOCK`.
4. Deduct stock quantities.
5. Increment stock versions.
6. Add audit logs.

Why all checks happen before deduction:

- If one item is short, no stock should be changed.
- The transaction rolls back cleanly.

### 13.4 Creating A Single Order

Endpoint:

```python
@router.post("", dependencies=[Depends(rate_limit_order_requests)])
def create_order(...)
```

Why rate limiting was attached here:

- The task requires rate limiting on `POST /orders`.
- `Depends(rate_limit_order_requests)` runs before the endpoint logic.
- If the IP has no token, the request stops with HTTP 429.

### 13.5 Bulk Orders

Endpoint:

```python
@router.post("/bulk")
def create_bulk_orders(...)
```

The bulk endpoint accepts up to 100 orders.

Important class:

```python
ThreadPoolExecutor
```

Why it was used:

- Bulk orders should process multiple orders concurrently.
- But starting 100 uncontrolled threads can overload the database.
- `ThreadPoolExecutor(max_workers=worker_count)` gives a bounded worker pool.

Worker count:

```python
worker_count = max(1, min(settings.bulk_worker_count, len(payload.orders)))
```

Why this was used:

- It uses `BULK_WORKER_COUNT` from `.env`.
- It never starts more workers than there are orders.
- It always uses at least one worker.

Each worker uses:

```python
db = SessionLocal()
```

Why each worker has its own session:

- SQLAlchemy sessions are not thread-safe.
- Sharing one session across threads can corrupt transaction state.
- Separate sessions keep each order independent.

Important result behavior:

- One failed order does not cancel others.
- Each result includes the original input index.
- Failures return an error message and machine-readable code.

### 13.6 Order Status Transitions

Allowed transitions:

- `pending` to `confirmed`
- `pending` to `failed`
- `confirmed` to `delivered`
- `confirmed` to `failed`

Blocked transitions:

- `delivered` back to anything active.
- `failed` back to anything active.

Why final states cannot reopen:

- Reopening delivered or failed orders can create wrong stock behavior.

Important lock:

```python
select(Order).where(Order.id == order_id).with_for_update()
```

Why order row is locked:

- Two users should not update the same order status at the same time.
- This keeps status transitions consistent.

When status changes from `pending` to `confirmed`, stock deduction happens inside the same transaction.

## 14. Rate Limiter

File: `app/services/rate_limiter.py`

The task requires:

- 10 requests per second per IP.
- Apply to `POST /orders`.
- Apply to `POST /orders/bulk`.
- Return HTTP 429 with `Retry-After`.

### 14.1 Token Bucket

Class:

```python
class TokenBucketRateLimiter:
```

Why token bucket was used:

- It is simple and matches the task requirement.
- Each IP gets a bucket.
- Tokens refill over time.
- A request consumes one token.

Important fields:

- `rate_per_second`: how fast tokens refill.
- `capacity`: maximum tokens in the bucket.
- `_buckets`: dictionary from IP address to bucket state.
- `_lock`: protects shared state.

Why `Lock` was used:

- Multiple requests can hit the API at the same time.
- `_buckets` is shared memory.
- The lock prevents race conditions while reading and updating bucket tokens.

Why `monotonic()` was used:

- It measures elapsed time safely.
- It is not affected by system clock changes.

Why `ceil()` was used:

- It calculates a whole-number `Retry-After` value.
- HTTP headers should use a simple number of seconds.

### 14.2 IP Detection

Function:

```python
def rate_limit_order_requests(request: Request) -> None:
```

It checks:

- `X-Forwarded-For` header if present.
- Otherwise `request.client.host`.

Why `X-Forwarded-For` support was added:

- In real deployments, APIs often sit behind a reverse proxy.
- The direct client may appear as the proxy unless forwarded headers are used.
- The concurrency test also uses different `X-Forwarded-For` values so it tests database locking instead of the rate limiter.

## 15. Reports API

File: `app/routers/reports.py`

Endpoints:

- `GET /reports/stock-summary`
- `GET /reports/top-products`

### 15.1 Stock Summary

Function:

```python
def get_stock_summary(...)
```

It returns total stock value per branch.

Important SQLAlchemy functions:

```python
func.sum(...)
func.coalesce(...)
```

Why `func.sum` was used:

- The database should calculate totals efficiently.
- It computes total quantity and total value.

Why `func.coalesce` was used:

- SQL `SUM` can return null if there are no rows.
- `coalesce` converts null to zero.

Stock value formula:

```text
stock.quantity * products.making_charges
```

### 15.2 Top Products

Function:

```python
def get_top_products(...)
```

It returns the top 5 products by sold quantity.

Filters:

- `from`
- `to`

Important condition:

```python
Order.status.in_([OrderStatus.confirmed.value, OrderStatus.delivered.value])
```

Why this was used:

- Pending orders should not count as sold.
- Failed orders should not count as sold.
- Confirmed and delivered orders are valid sales.

## 16. Seed Script

File: `scripts/seed.py`

Purpose:

- Create sample data for testing.
- Make the database useful immediately after setup.

It creates:

- 2 seed branches.
- 10 seed products.
- Stock for every product in both branches.
- 3 sample orders with different statuses.

Important function:

```python
get_or_create_branch(...)
```

Why it was used:

- The script can run multiple times.
- It avoids duplicating branch records.

Important function:

```python
get_or_create_product(...)
```

Why it was used:

- It avoids duplicate products.
- If a seed product was soft deleted, it restores it.

Important function:

```python
upsert_stock(...)
```

Why it was used:

- It creates stock if missing.
- It adjusts stock if quantity differs.
- It writes audit logs for changes.

Important reuse:

```python
_create_order_atomic(db, payload)
```

Why the seed script reuses the order helper:

- Seed orders use the same stock deduction and audit behavior as normal API orders.
- This avoids a separate, inconsistent order creation path.

## 17. Concurrency Test Script

File: `scripts/concurrency_test.py`

Purpose:

- Prove that the API prevents overselling.

Flow:

1. Create a new branch.
2. Create a new product.
3. Create stock with quantity 5.
4. Fire 20 concurrent order requests.
5. Print success count, failure count, and final stock.

Important class:

```python
ThreadPoolExecutor(max_workers=20)
```

Why it was used:

- It creates concurrent requests.
- It simulates many users ordering at the same time.

Expected result:

```json
{
  "starting_stock": 5,
  "total_requests": 20,
  "succeeded": 5,
  "failed_409": 15,
  "rate_limited": 0,
  "final_stock": 0
}
```

Why this proves correctness:

- Only 5 units existed.
- Exactly 5 requests succeeded.
- The remaining 15 failed with conflict.
- Final stock is 0, not negative.

## 18. Request Flow Example: Create Order

When a client sends:

```text
POST /orders
```

The flow is:

1. FastAPI receives the HTTP request.
2. Pydantic validates the JSON body into `OrderCreate`.
3. The rate limiter dependency checks the client IP bucket.
4. `get_db` creates a database session.
5. `create_order` calls `_create_order_atomic`.
6. `_create_order_atomic` opens a transaction.
7. Branch and products are validated.
8. Order row is created.
9. Order items are created.
10. Stock rows are locked with `SELECT ... FOR UPDATE`.
11. Available quantity is checked.
12. Stock is deducted.
13. Audit logs are created.
14. Transaction commits.
15. Order is loaded with line items.
16. FastAPI serializes the response as JSON.

If any check fails before commit:

- The transaction rolls back.
- Stock remains unchanged.
- Audit logs are not written.

## 19. Request Flow Example: Stock Transfer

When a client sends:

```text
POST /stock/transfer
```

The flow is:

1. Pydantic validates `product_id`, branch IDs, and quantity.
2. Validation checks source and destination branches are different.
3. The endpoint sorts branch IDs.
4. It starts a transaction.
5. It validates product and branches.
6. It locks stock rows in sorted branch order.
7. It checks source quantity.
8. It deducts source stock.
9. It adds destination stock.
10. It writes two audit logs.
11. It commits.

If source stock is too low:

- API returns `INSUFFICIENT_STOCK`.
- No stock changes are committed.
- No transfer audit logs are committed.

## 20. Why Transactions Are Important

Transactions make multiple database operations behave like one unit.

Example order transaction:

- Create order.
- Create order items.
- Deduct stock.
- Write audit logs.

All of these must succeed together. If stock is insufficient, none of them should be saved.

This is why the project uses:

```python
with db.begin():
```

`db.begin()` starts a transaction. If an exception happens inside the block, SQLAlchemy rolls it back.

## 21. Why `SELECT ... FOR UPDATE` Is Important

Without row locking, overselling can happen.

Example without locking:

1. Stock is 5.
2. Request A reads stock as 5.
3. Request B reads stock as 5.
4. Both think stock is available.
5. Both deduct.
6. Final stock can become wrong.

With `SELECT ... FOR UPDATE`:

1. Request A locks stock row.
2. Request B must wait.
3. Request A deducts and commits.
4. Request B reads the updated quantity.
5. Request B succeeds only if stock is still enough.

This is the core concurrency protection in the project.

## 22. API Testing With Postman

Base URL:

```text
http://127.0.0.1:8000
```

Useful test order:

1. `POST /products`
2. `POST /branches`
3. `POST /stock`
4. `POST /orders`
5. `GET /stock?branch_id=...`
6. `POST /stock/transfer`
7. `GET /reports/stock-summary`
8. `GET /reports/top-products`

Common mistakes:

- Use `/orders`, not `/order`.
- Use `/products`, not `/product`.
- Product ID must exist before creating stock.
- Stock must exist before creating an order.
- Source and destination branch must both have stock rows before transferring.

## 23. Seeing Data In pgAdmin

In pgAdmin:

```text
Servers
  PostgreSQL 18
    Databases
      jewelry_inventory
        Schemas
          public
            Tables
```

Right-click a table and choose:

```text
View/Edit Data -> All Rows
```

Useful SQL:

```sql
SELECT * FROM products;
SELECT * FROM branches;
SELECT * FROM stock;
SELECT * FROM orders;
SELECT * FROM order_items;
SELECT * FROM audit_logs ORDER BY created_at DESC;
```

Joined stock query:

```sql
SELECT
    s.id,
    p.name AS product_name,
    b.name AS branch_name,
    s.quantity,
    s.low_stock_threshold,
    s.version,
    s.updated_at
FROM stock s
JOIN products p ON p.id = s.product_id
JOIN branches b ON b.id = s.branch_id
ORDER BY b.id, p.id;
```

## 24. GitHub Preparation

The project includes `.gitignore`.

Important ignored files:

- `.env`
- `.venv/`
- `__pycache__/`
- temporary cache folders

Why `.env` is ignored:

- It contains local credentials.
- It should not be pushed to GitHub.

The project includes `.env.example`.

Why `.env.example` exists:

- It documents required environment variables.
- It lets reviewers create their own `.env`.

## 25. Current Feature Status

Implemented:

- Product CRUD.
- Soft delete.
- Product version conflict detection.
- Branch create/list.
- Stock create/list.
- Deadlock-safe stock transfer.
- Audit logs for stock mutations.
- Order create/list/get/status update.
- Oversell prevention.
- Bulk order worker pool.
- Per-IP token bucket rate limiter.
- Reports.
- Seed script.
- Concurrency test script.
- README.

Known limitations:

- JWT authentication is not implemented.
- Pagination is not implemented.
- `GET /audit-log` endpoint is not implemented, although audit data is stored.
- The rate limiter is in-process, so multiple server processes would not share limiter state.

## 26. Final Summary

This backend is built around transactional inventory correctness. The database connection is centralized in `app/db/session.py`, configuration is loaded from `.env` through `app/config.py`, and tables are defined with SQLAlchemy models in `app/db/models.py`.

Alembic reads `Base.metadata` and uses the app's database URL to create and apply migrations. That is how the tables were added to PostgreSQL.

The most important business logic is in stock transfer and order creation. Both use database transactions and row locks. Stock transfer locks rows in sorted branch order to avoid deadlocks. Order placement locks stock rows in sorted product order to prevent overselling.

Every stock mutation writes an audit log in the same transaction. If the stock change fails, the audit log also rolls back.

Bulk orders use a bounded worker pool and each worker uses its own database session. The rate limiter uses a thread-safe token bucket to protect order endpoints.

The project is structured, testable, and aligned with the client requirements in the interview task.
