"""Unit tests for the Redis fixed-window rate limiter (Requirements 15.5, 15.6, 15.7)."""

import asyncio
import json

import pytest
from api.ratelimit import RateLimiter, RateLimitExceeded, rate_limit_exceeded_handler


class MemoryStore:
    """In-memory stand-in for the two Redis commands the limiter issues."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]

    async def expire(self, name: str, time: int) -> bool:  # noqa: A002
        self.ttls[name] = time
        return True


def _limiter(store: MemoryStore, now: list[float], **kwargs: int) -> RateLimiter:
    return RateLimiter(store, clock=lambda: now[0], **kwargs)


def test_allows_up_to_limit_then_429_with_retry_after() -> None:
    store, now = MemoryStore(), [120.0 + 10.0]
    limiter = _limiter(store, now, anon_limit=3)

    async def run() -> None:
        for _ in range(3):
            await limiter.enforce(None, "1.2.3.4")
        with pytest.raises(RateLimitExceeded) as info:
            await limiter.enforce(None, "1.2.3.4")
        assert info.value.retry_after == 50
        response = await rate_limit_exceeded_handler(None, info.value)  # type: ignore[arg-type]
        assert response.status_code == 429
        assert response.headers["retry-after"] == "50"
        assert json.loads(response.body)["code"] == "rate_limited"

    asyncio.run(run())
    assert store.ttls == {"rl:anon:1.2.3.4:2": 60}


def test_default_limit_is_60_per_minute() -> None:
    store, now = MemoryStore(), [0.0]
    limiter = _limiter(store, now)

    async def run() -> None:
        for _ in range(60):
            await limiter.enforce("u1", None)
        with pytest.raises(RateLimitExceeded):
            await limiter.enforce("u1", None)

    asyncio.run(run())


def test_scopes_identifiers_and_windows_are_independent() -> None:
    store, now = MemoryStore(), [0.0]
    limiter = _limiter(store, now, user_limit=1, anon_limit=1)

    async def run() -> None:
        await limiter.enforce("u1", "9.9.9.9")  # user scope ignores the IP
        await limiter.enforce(None, "9.9.9.9")  # anon scope has its own counter
        await limiter.enforce("u2", None)
        await limiter.enforce(None, "8.8.8.8")
        with pytest.raises(RateLimitExceeded):
            await limiter.enforce("u1", None)
        now[0] = 60.0  # next window starts fresh
        await limiter.enforce("u1", None)

    asyncio.run(run())
    assert "rl:user:u1:0" in store.counts and "rl:user:u1:1" in store.counts


def test_invalid_configuration_rejected() -> None:
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(MemoryStore(), user_limit=0)
