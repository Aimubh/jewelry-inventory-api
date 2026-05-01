# Jewelry Inventory API

REST API backend for jewelry inventory, branch-wise stock, order placement, stock transfers, bulk order processing, audit logs, and reports.

The implementation focuses on inventory correctness under concurrent requests. PostgreSQL row locks are used for stock-changing flows.

## Tech Stack

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic
- Pydantic

## Setup

Create and activate a virtual environment, then install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create `.env` in the project root:

```env
DATABASE_URL=postgresql+psycopg://postgres:123@localhost:5432/jewelry_inventory
PORT=8000
BULK_WORKER_COUNT=5
RATE_LIMIT_RPS=10
```

Create the PostgreSQL database if it does not already exist:

```sql
CREATE DATABASE jewelry_inventory;
```

Run migrations:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

Seed sample data:

```powershell
.\.venv\Scripts\python.exe scripts\seed.py
```

Start the API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open:

```text
http://127.0.0.1:8000/docs
```

## Environment Variables

| Variable | Example | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:123@localhost:5432/jewelry_inventory` | SQLAlchemy PostgreSQL connection string |
| `PORT` | `8000` | Local server port |
| `BULK_WORKER_COUNT` | `5` | Maximum worker count for `POST /orders/bulk` |
| `RATE_LIMIT_RPS` | `10` | Requests per second per IP for order endpoints |

## Main Endpoints

```text
GET    /
GET    /health

POST   /branches
GET    /branches

POST   /products
GET    /products
PUT    /products/{product_id}
DELETE /products/{product_id}

POST   /stock
GET    /stock
POST   /stock/transfer

POST   /orders
POST   /orders/bulk
GET    /orders
GET    /orders/{order_id}
PATCH  /orders/{order_id}/status

GET    /reports/stock-summary
GET    /reports/top-products
```

## Locking Strategy

Order placement uses pessimistic locking with `SELECT ... FOR UPDATE` on stock rows. This prevents overselling when many users order the same product at the same time.

For orders with multiple products, stock rows are locked in ascending `product_id` order to reduce deadlock risk.

Stock transfers also use `SELECT ... FOR UPDATE`. The source and destination stock rows are locked in ascending `branch_id` order, so opposite-direction transfers cannot lock rows in conflicting order.

## Audit Logs

Every stock mutation writes audit logs inside the same database transaction:

- initial stock creation
- stock transfer source/destination changes
- confirmed order stock deductions
- seed stock adjustments

If the stock mutation rolls back, its audit log rolls back too.

## Bulk Orders

`POST /orders/bulk` accepts up to 100 orders.

Each order is processed independently by a bounded worker pool. One failed order does not cancel the others. Each result includes the original input index.

The worker count comes from:

```env
BULK_WORKER_COUNT=5
```

## Rate Limiting

`POST /orders` and `POST /orders/bulk` are protected by an in-process token bucket limiter.

Default:

```env
RATE_LIMIT_RPS=10
```

When the limit is exceeded, the API returns:

```json
{
  "error": "rate limit exceeded, try again in 1 second",
  "code": "RATE_LIMIT_EXCEEDED"
}
```

The response includes a `Retry-After` header.

## Concurrency Test

Run the API first, then execute:

```powershell
.\.venv\Scripts\python.exe scripts\concurrency_test.py
```

The script creates a new product with 5 units in stock and fires 20 concurrent order requests for 1 unit each.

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

The script sends distinct `X-Forwarded-For` client IPs so the test exercises database locking instead of the rate limiter.

## Error Shape

API errors use:

```json
{
  "error": "human readable message",
  "code": "MACHINE_READABLE_CODE"
}
```

Validation errors return HTTP 422 with field-level details.

## Known Limitations

- JWT authentication is not implemented.
- Pagination is not implemented yet for list endpoints.
- `GET /audit-log` is not implemented; audit data is stored and queryable in the database.
- The rate limiter is in-process, so multiple API server processes would each have their own bucket state.
- `X-Forwarded-For` is read directly for proxy-aware client IP detection; production deployments should only trust this header from a trusted reverse proxy.
