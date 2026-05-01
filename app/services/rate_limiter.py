from dataclasses import dataclass
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import Request

from app.config import settings
from app.errors import APIError


@dataclass
class TokenBucket:
    tokens: float
    updated_at: float


class TokenBucketRateLimiter:
    def __init__(self, rate_per_second: int) -> None:
        self.rate_per_second = max(rate_per_second, 1)
        self.capacity = float(self.rate_per_second)
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = monotonic()

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                self._buckets[key] = TokenBucket(tokens=self.capacity - 1, updated_at=now)
                return True, 0

            elapsed = now - bucket.updated_at
            bucket.tokens = min(
                self.capacity,
                bucket.tokens + elapsed * self.rate_per_second,
            )
            bucket.updated_at = now

            if bucket.tokens >= 1:
                bucket.tokens -= 1
                return True, 0

            retry_after = ceil((1 - bucket.tokens) / self.rate_per_second)
            return False, max(retry_after, 1)


orders_limiter = TokenBucketRateLimiter(settings.rate_limit_rps)


def rate_limit_order_requests(request: Request) -> None:
    forwarded_for = request.headers.get("x-forwarded-for")
    client_ip = (
        forwarded_for.split(",")[0].strip()
        if forwarded_for
        else request.client.host if request.client else "unknown"
    )
    allowed, retry_after = orders_limiter.allow(client_ip)
    if allowed:
        return

    raise APIError(
        429,
        f"rate limit exceeded, try again in {retry_after} second",
        "RATE_LIMIT_EXCEEDED",
        headers={"Retry-After": str(retry_after)},
    )
