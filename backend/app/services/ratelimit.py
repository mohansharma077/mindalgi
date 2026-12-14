"""Per-key sliding-window rate limits for sensitive endpoints (sign-in, sign-up, verification, password reset).

The global middleware limit is per client IP, but behind the Next.js proxy every browser arrives from
127.0.0.1, so on its own it can't stop someone guessing one account's password. These limits are keyed on
the real client address and on the email address being tried.
In memory: fine for one server process. Use Redis or similar if you run several.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from ..config import get_settings

_LOCK = threading.Lock()
_HITS: dict[tuple[str, str], deque] = defaultdict(deque)
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}

# bucket: (max requests, window seconds)
LIMITS: dict[str, tuple[int, int]] = {
    "login:ip": (30, 300), "login:email": (10, 300),
    "signup:ip": (10, 3600),
    "verify:ip": (30, 900),
    "resend:ip": (10, 3600), "resend:email": (3, 900),
    "forgot:ip": (10, 3600), "forgot:email": (3, 900),
    "reset:ip": (20, 900),
    "delete:user": (5, 900),
}


def client_ip(request: Request) -> str:
    """The browser's address. Forwarding headers are only trusted from the local proxy (Next.js) in front of us.

    Behind Cloudflare, CF-Connecting-IP is set by Cloudflare itself (a visitor can't forge it), so it wins over
    X-Forwarded-For, whose first entry a visitor can choose.
    """
    peer = request.client.host if request.client else "?"
    if peer in _LOOPBACK:
        cf = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf:
            return cf[:64]
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()[:64] or peer
    return peer


def hit(bucket: str, key: str) -> None:
    """Count one attempt; raise 429 (with Retry-After) once the bucket's limit is reached."""
    if not get_settings().auth_rate_limits:
        return
    limit, window = LIMITS[bucket]
    now = time.monotonic()
    k = (bucket, (key or "").lower())
    with _LOCK:
        q = _HITS[k]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            retry = int(window - (now - q[0])) + 1
            raise HTTPException(429, {"message": "Too many attempts. Please wait a few minutes and try again.",
                                      "code": "rate_limited", "retry_after": retry},
                                headers={"Retry-After": str(retry)})
        q.append(now)


def reset() -> None:
    with _LOCK:
        _HITS.clear()
