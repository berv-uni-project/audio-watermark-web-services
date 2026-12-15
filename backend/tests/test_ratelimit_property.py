"""Property test for rate limiting (threshold clause).

Feature: watermark-platform-modernisation, Property 35: Rate limiting counts requests per window
and per scope (full title: "Rate limiting counts requests per window and per scope")

**Validates: Requirements 15.5, 15.6, 15.7**

The exempt-path clause is covered by the second property below (task 15.4).
"""

from __future__ import annotations

import asyncio
import io
import os
from collections import Counter
from unittest import mock

from api.app import create_app
from api.auth import UserIdentity
from api.ratelimit import RateLimiter, RateLimitExceeded, rate_limit_exceeded_handler
from api.settings import load_settings
from fastapi.testclient import TestClient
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


_ENV = {
    "DATABASE_URL": "postgresql://u@localhost/db",
    "REDIS_URL": "redis://localhost:6379/0",
    "TOKEN_ISSUER": "https://issuer.invalid/",
    "TOKEN_AUDIENCE": "aud",
    "TOKEN_JWKS_URL": "https://issuer.invalid/jwks.json",
    "S3_BUCKET": "bucket",
    "DEBUG": "true",
}
_PATHS = ["/health/live", "/health/ready", "/openapi.json"]


class _AppStore(_MemoryStore):
    """Memory store that the app's limiter can use as its Redis client."""


class _Verifier:
    """Never reached: the paths under test are public."""

    def verify(self, token: str | None) -> UserIdentity:
        """Reject everything."""
        raise AssertionError(token)


async def _ok() -> None:
    return None


# Feature: watermark-platform-modernisation, Property 35: Rate limiting counts requests per
# window and per scope (exempt-path clause)
# **Validates: Requirements 15.5, 15.6, 15.7**
@settings(max_examples=100, deadline=None)
@given(
    exempt=st.lists(st.sampled_from(_PATHS), min_size=1, max_size=3, unique=True),
    limit=st.integers(min_value=1, max_value=5),
    extra=st.integers(min_value=1, max_value=15),
)
def test_exempt_paths_never_429_while_other_paths_are(
    exempt: list[str], limit: int, extra: int
) -> None:
    """Exempt paths never get 429 however often they are called, other paths do past the limit."""
    env = {
        **_ENV,
        "RATE_LIMIT_ANON_PER_MIN": str(limit),
        "RATE_LIMIT_EXEMPT_PATHS": ",".join(exempt),
    }
    with mock.patch.dict(os.environ, env):
        app_settings = load_settings()
    store = _AppStore()
    client = TestClient(
        create_app(
            app_settings,
            verifier=_Verifier(),  # type: ignore[arg-type]
            redis_client=store,  # type: ignore[arg-type]
            readiness_checks={"database": _ok, "redis": _ok, "object_store": _ok},
            log_stream=io.StringIO(),
        )
    )
    total = limit + extra

    for path in exempt:
        assert all(client.get(path).status_code != 429 for _ in range(total))
    assert not store.counts  # exempt requests are not counted at all

    for path in (p for p in _PATHS if p not in exempt):
        store.counts.clear()
        assert [client.get(path).status_code for _ in range(limit)] == [200] * limit
        assert all(client.get(path).status_code == 429 for _ in range(extra))
