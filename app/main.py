from fastapi import FastAPI

from app.errors import register_error_handlers
from app.routers import branches, orders, products, reports, stock


app = FastAPI(title="Jewelry Inventory API")
register_error_handlers(app)
app.include_router(branches.router)
app.include_router(orders.router)
app.include_router(products.router)
app.include_router(reports.router)
app.include_router(stock.router)


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "message": "Jewelry Inventory API is running",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
