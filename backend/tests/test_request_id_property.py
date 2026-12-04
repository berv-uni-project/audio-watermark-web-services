"""Property test for request ID consistency between response and logs (Req 15.4)."""
# ruff sorts ``api`` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order,redefined-outer-name,unused-argument,too-many-arguments
# pylint: disable=too-many-positional-arguments,missing-function-docstring,too-few-public-methods

import io
import json
import re
from collections.abc import Iterator

import pytest
from api.app import create_app
from api.auth import AuthenticationError, UserIdentity
from api.settings import Settings, load_settings
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from redis.exceptions import ConnectionError as RedisConnectionError

ENV = {
    "DATABASE_URL": "postgresql://u@localhost/db",
    "REDIS_URL": "redis://localhost:6379/0",
    "TOKEN_ISSUER": "https://issuer.invalid/",
    "TOKEN_AUDIENCE": "aud",
    "TOKEN_JWKS_URL": "https://issuer.invalid/jwks.json",
    "S3_BUCKET": "bucket",
    "DEBUG": "true",
}


class _Verifier:
    def verify(self, token: str | None) -> UserIdentity:
        if not token or not token.startswith("user-"):
            raise AuthenticationError("token_invalid_signature", "Token signature is invalid.")
        return UserIdentity(sub=token)


class _Redis:
    """Counting Redis stand-in. With ``fail`` set it raises, which makes the app log a warning."""

    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.counts: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        if self.fail:
            raise RedisConnectionError("down")
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]

    async def expire(self, name: str, time: int) -> bool:  # noqa: ARG002
        return True


async def _ok() -> None:
    return None


async def _down() -> None:
    raise ConnectionError("down")


@pytest.fixture(scope="module")
def app_settings() -> Iterator[Settings]:
    patch = pytest.MonkeyPatch()
    for name, value in ENV.items():
        patch.setenv(name, value)
    try:
        yield load_settings()
    finally:
        patch.undo()


_VALID_ID = re.compile(r"[A-Za-z0-9._\-]{1,64}")
_SAFE_ID = st.from_regex(r"[A-Za-z0-9._\-]{1,64}", fullmatch=True)
# Includes empty, over-long, and injected-text values that the middleware must replace.
_UNSAFE_ID = st.one_of(
    st.just(""),
    st.text(alphabet="abc \t{}\"'\\/:;<>%", min_size=1, max_size=20).filter(
        lambda s: not s.isalnum()
    ),
    st.text(alphabet="abc123", min_size=65, max_size=100),
)
_INBOUND_ID = st.one_of(st.none(), _SAFE_ID, _UNSAFE_ID)
_PATHS = st.sampled_from(
    ["/health/live", "/health/ready", "/formats", "/metrics", "/does-not-exist"]
)
_AUTH = st.sampled_from([None, "Bearer user-a", "Bearer bad"])


# Feature: watermark-platform-modernisation, Property 36: Request ID is consistent between
# response and logs
# **Validates: Requirements 15.4**
@settings(max_examples=100, deadline=None)
@given(
    inbound=_INBOUND_ID,
    path=_PATHS,
    auth=_AUTH,
    redis_fails=st.booleans(),
    ready_down=st.booleans(),
)
def test_response_request_id_equals_every_log_line_request_id(  # noqa: PLR0913
    app_settings: Settings,
    inbound: str | None,
    path: str,
    auth: str | None,
    redis_fails: bool,
    ready_down: bool,
) -> None:
    stream = io.StringIO()
    app = create_app(
        app_settings,
        verifier=_Verifier(),  # type: ignore[arg-type]
        redis_client=_Redis(redis_fails),  # type: ignore[arg-type]
        readiness_checks={
            "database": _down if ready_down else _ok,
            "redis": _ok,
            "object_store": _ok,
        },
        log_stream=stream,
    )
    headers: dict[str, str] = {}
    if inbound is not None:
        headers["X-Request-ID"] = inbound
    if auth is not None:
        headers["Authorization"] = auth

    response = TestClient(app).get(path, headers=headers)

    response_id = response.headers["X-Request-ID"]
    assert response_id
    if inbound is not None and _VALID_ID.fullmatch(inbound):
        assert response_id == inbound
    # The test client's own httpx log line is emitted outside the request, so it is excluded.
    records = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    records = [r for r in records if r["logger"] != "httpx"]
    assert records, "the access log line is always written"
    assert any(r["message"] == "request" for r in records)
    assert all(r.get("request_id") == response_id for r in records)
