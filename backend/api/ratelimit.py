"""Redis fixed-window rate limiter (Requirements 15.5, 15.6, 15.7).

Each request increments the counter ``rl:<scope>:<id>:<window index>`` and sets its expiry. The
window index is ``floor(now / window_seconds)``, which is the minute for the default 60 s window.
A request over the limit gets a :class:`RateLimitExceeded` carrying the seconds until the window
ends, which :func:`rate_limit_exceeded_handler` turns into HTTP 429 with ``Retry-After``.

Paths in ``RATE_LIMIT_EXEMPT_PATHS`` are skipped by ``RateLimitMiddleware`` in ``api.app``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from time import time as wall_clock
from typing import Protocol

from fastapi import Request
from fastapi.responses import JSONResponse

SCOPE_USER = "user"
SCOPE_ANON = "anon"
DEFAULT_LIMIT_PER_MIN = 60
DEFAULT_WINDOW_SECONDS = 60
UNKNOWN_CLIENT = "unknown"


class CounterStore(Protocol):
    """The part of an asyncio Redis client the limiter uses."""

    async def incr(self, name: str) -> int:
        """Increment ``name`` and return the new value."""

    async def expire(self, name: str, time: int) -> object:
        """Set the time to live of ``name`` in seconds."""


@dataclass(frozen=True)
class Decision:
    """Outcome of one rate-limit check."""

    allowed: bool
    limit: int
    count: int
    remaining: int
    retry_after: int  # seconds until the current window ends, at least 1


class RateLimitExceeded(Exception):
    """Raised when a scope has used up its limit for the current window."""

    def __init__(self, decision: Decision) -> None:
        super().__init__("rate limit exceeded")
        self.decision = decision

    @property
    def retry_after(self) -> int:
        """Seconds until the window ends."""
        return self.decision.retry_after


class RateLimiter:
    """Fixed-window counter in Redis (``INCR`` plus ``EXPIRE``)."""

    def __init__(
        self,
        store: CounterStore,
        *,
        user_limit: int = DEFAULT_LIMIT_PER_MIN,
        anon_limit: int = DEFAULT_LIMIT_PER_MIN,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        clock: Callable[[], float] = wall_clock,
    ) -> None:
        if min(user_limit, anon_limit, window_seconds) <= 0:
            raise ValueError("limits and window must be positive")
        self._store = store
        self._user_limit = user_limit
        self._anon_limit = anon_limit
        self._window = window_seconds
        self._clock = clock

    @staticmethod
    def key(scope: str, identifier: str, window_index: int) -> str:
        """Build the Redis key `rl:<scope>:<id>:<window index>`."""
        return f"rl:{scope}:{identifier}:{window_index}"

    async def check(self, scope: str, identifier: str, limit: int) -> Decision:
        """Count one request for ``scope``/``identifier`` and report whether it is allowed."""
        now = self._clock()
        index = int(now // self._window)
        key = self.key(scope, identifier, index)
        count = await self._store.incr(key)
        # Always set the expiry so a crash between the two calls cannot leave a key without TTL.
        await self._store.expire(key, self._window)
        retry_after = max(1, math.ceil((index + 1) * self._window - now))
        return Decision(
            allowed=count <= limit,
            limit=limit,
            count=count,
            remaining=max(0, limit - count),
            retry_after=retry_after,
        )

    async def enforce(self, user_id: str | None, client_ip: str | None) -> Decision:
        """Check a request: scope ``user`` for a verified user, else ``anon`` by client IP.

        Raises :class:`RateLimitExceeded` when the limit is exceeded.
        """
        if user_id:
            decision = await self.check(SCOPE_USER, user_id, self._user_limit)
        else:
            decision = await self.check(SCOPE_ANON, client_ip or UNKNOWN_CLIENT, self._anon_limit)
        if not decision.allowed:
            raise RateLimitExceeded(decision)
        return decision


async def rate_limit_exceeded_handler(_request: Request, exc: Exception) -> JSONResponse:
    """FastAPI exception handler: HTTP 429 with a ``Retry-After`` header (Req 15.7)."""
    if not isinstance(exc, RateLimitExceeded):
        raise exc
    return JSONResponse(
        status_code=429,
        content={"code": "rate_limited", "message": "Too many requests. Try again later."},
        headers={"Retry-After": str(exc.retry_after)},
    )
