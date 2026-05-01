from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed


BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def request_json(
    method: str,
    path: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict | list | None]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        BASE_URL + path,
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method=method,
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw_body = response.read().decode("utf-8")
            return response.status, json.loads(raw_body) if raw_body else None
    except urllib.error.HTTPError as exc:
        raw_body = exc.read().decode("utf-8")
        return exc.code, json.loads(raw_body) if raw_body else None


def main() -> None:
    suffix = int(time.time())

    branch_status, branch = request_json(
        "POST",
        "/branches",
        {"name": f"Race Test Branch {suffix}", "city": "Bengaluru"},
    )
    if branch_status != 201 or not isinstance(branch, dict):
        raise RuntimeError(f"could not create branch: {branch_status} {branch}")

    product_status, product = request_json(
        "POST",
        "/products",
        {
            "name": f"Race Test Ring {suffix}",
            "category": "ring",
            "metal_type": "gold",
            "purity": "22K",
            "gross_weight": "6.000",
            "net_weight": "5.700",
            "making_charges": "2500.00",
        },
    )
    if product_status != 201 or not isinstance(product, dict):
        raise RuntimeError(f"could not create product: {product_status} {product}")

    stock_status, stock = request_json(
        "POST",
        "/stock",
        {
            "product_id": product["id"],
            "branch_id": branch["id"],
            "quantity": 5,
            "low_stock_threshold": 1,
        },
    )
    if stock_status != 201:
        raise RuntimeError(f"could not create stock: {stock_status} {stock}")

    def place_order(index: int) -> tuple[int, dict | list | None]:
        return request_json(
            "POST",
            "/orders",
            {
                "customer_name": f"Race Customer {index}",
                "customer_phone": f"790000{index:04d}",
                "branch_id": branch["id"],
                "items": [{"product_id": product["id"], "quantity": 1}],
            },
            headers={"X-Forwarded-For": f"10.20.30.{index + 1}"},
        )

    results: list[tuple[int, dict | list | None]] = []
    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(place_order, index) for index in range(20)]
        for future in as_completed(futures):
            results.append(future.result())

    stock_list_status, stock_rows = request_json("GET", f"/stock?branch_id={branch['id']}")
    if stock_list_status != 200 or not isinstance(stock_rows, list):
        raise RuntimeError(f"could not read final stock: {stock_list_status} {stock_rows}")

    final_stock = next(row for row in stock_rows if row["product_id"] == product["id"])
    succeeded = sum(1 for status, _ in results if status == 201)
    failed_409 = sum(1 for status, _ in results if status == 409)
    rate_limited = sum(1 for status, _ in results if status == 429)

    print(json.dumps(
        {
            "product_id": product["id"],
            "branch_id": branch["id"],
            "starting_stock": 5,
            "total_requests": 20,
            "succeeded": succeeded,
            "failed_409": failed_409,
            "rate_limited": rate_limited,
            "final_stock": final_stock["quantity"],
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()
