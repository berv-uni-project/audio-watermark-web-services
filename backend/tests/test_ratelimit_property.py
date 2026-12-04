"""Property test for rate limiting (threshold clause).

Feature: watermark-platform-modernisation, Property 35: Rate limiting counts requests per window
and per scope (full title: "Rate limiting counts requests per window and per scope")

**Validates: Requirements 15.5, 15.6, 15.7**

The exempt-path clause is covered by task 15.4, not here.
"""

from __future__ import annotations

import asyncio
from collections import Counter

from api.ratelimit import RateLimiter, RateLimitExceeded, rate_limit_exceeded_handler
from hypothesis import given, settings
from hypothesis import strategies as st

_WINDOW = 60


class _MemoryStore:
    """In-memory stand-in for the two Redis commands the limiter issues."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        """Increment and return the counter."""
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]

    async def expire(self, name: str, time: int) -> bool:  # noqa: A002, ARG002
        """Accept the expiry and ignore it (the test never lets time pass inside a window)."""
        del name, time
        return True


_ids = st.sampled_from(["a", "b", "c"])
# (user id or None for anonymous, client IP)
_callers = st.tuples(st.none() | _ids, st.sampled_from(["10.0.0.1", "10.0.0.2"]))


@settings(max_examples=100, deadline=None)
@given(
    user_limit=st.integers(min_value=1, max_value=8),
    anon_limit=st.integers(min_value=1, max_value=8),
    window_offset=st.floats(min_value=0, max_value=_WINDOW - 1),
    window_index=st.integers(min_value=0, max_value=10_000),
    callers=st.lists(_callers, min_size=1, max_size=60),
)
def test_requests_over_limit_get_429_per_scope_and_window(
    user_limit: int,
    anon_limit: int,
    window_offset: float,
    window_index: int,
    callers: list[tuple[str | None, str]],
) -> None:
    """Requests beyond the limit get 429, the rest pass, per scope and window."""
    now = [window_index * _WINDOW + window_offset]
    limiter = RateLimiter(
        _MemoryStore(),
        user_limit=user_limit,
        anon_limit=anon_limit,
        window_seconds=_WINDOW,
        clock=lambda: now[0],
    )

    async def run() -> None:
        seen: Counter[tuple[str, str]] = Counter()
        for user_id, ip in callers:
            # Authenticated callers count per user id, anonymous callers per client IP.
            scope_key = ("user", user_id) if user_id else ("anon", ip)
            limit = user_limit if user_id else anon_limit
            seen[scope_key] += 1
            try:
                decision = await limiter.enforce(user_id, ip)
            except RateLimitExceeded as exc:
                assert seen[scope_key] > limit
                assert 1 <= exc.retry_after <= _WINDOW
                response = await rate_limit_exceeded_handler(None, exc)  # type: ignore[arg-type]
                assert response.status_code == 429
                assert response.headers["retry-after"] == str(exc.retry_after)
            else:
                assert seen[scope_key] <= limit
                assert decision.allowed

        # A new window starts with fresh counters for every scope.
        now[0] += _WINDOW
        user_id, ip = callers[0]
        decision = await limiter.enforce(user_id, ip)
        assert decision.count == 1

    asyncio.run(run())
