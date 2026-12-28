"""Security headers, public read-only mode, rate limiting and input limits."""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable
from urllib.parse import urlparse

from app.config import (
    max_request_body_bytes,
    rate_limit_max_requests,
    rate_limit_mutation_max_requests,
    rate_limit_window_seconds,
)

PUBLIC_MODE_REVIEW_MESSAGE = (
    "Public read-only demo: visitor review actions are disabled and do not change shared state."
)
PUBLIC_MODE_TOGGLE_MESSAGE = (
    "Public read-only demo: visitor rule toggles are disabled and do not change shared state."
)


class PublicModeError(RuntimeError):
    """Raised when a visitor attempts a state-changing action in public mode."""


SECURITY_HEADERS: dict[str, str] = {
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
}


def apply_security_headers(headers) -> None:
    """Set security headers on a Starlette/FastAPI response headers object."""
    for key, value in SECURITY_HEADERS.items():
        headers[key] = value


def is_allowed_origin(origin: str | None) -> bool:
    if not origin:
        return False
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    return parsed.hostname in {"grounded-review.ssc-i.com", "localhost", "127.0.0.1"}


def client_key(headers, client_host: str | None) -> str:
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    real_ip = headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return client_host or "unknown"


class SlidingWindowRateLimiter:
    """In-memory sliding-window limiter.

    On serverless platforms each warm instance has its own limiter; it is a
    best-effort public-demo control, not a distributed quota.
    """

    def __init__(
        self,
        max_requests: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_requests = int(max_requests)
        self.window_seconds = int(window_seconds)
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> tuple[bool, dict]:
        moment = self._clock() if now is None else float(now)
        with self._lock:
            bucket = self._events.setdefault(key, deque())
            cutoff = moment - self.window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(math.ceil(bucket[0] + self.window_seconds - moment)))
                return False, {"remaining": 0, "retry_after": retry_after}
            bucket.append(moment)
            return True, {
                "remaining": max(0, self.max_requests - len(bucket)),
                "retry_after": 0,
            }

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


_lock = threading.Lock()
_limiters: dict | None = None
_limiter_config: tuple | None = None


def get_limiters() -> dict:
    global _limiters, _limiter_config
    config = (
        rate_limit_max_requests(),
        rate_limit_mutation_max_requests(),
        rate_limit_window_seconds(),
    )
    with _lock:
        if _limiters is None or _limiter_config != config:
            general_max, mutation_max, window = config
            _limiters = {
                "general": SlidingWindowRateLimiter(general_max, window),
                "mutation": SlidingWindowRateLimiter(mutation_max, window),
                "config": config,
            }
            _limiter_config = config
        return _limiters


def reset_rate_limiters() -> None:
    with _lock:
        if _limiters is not None:
            _limiters["general"].reset()
            _limiters["mutation"].reset()


def body_too_large(content_length: str | None) -> bool:
    if not content_length:
        return False
    try:
        length = int(content_length)
    except (TypeError, ValueError):
        return False
    return length > max_request_body_bytes()
