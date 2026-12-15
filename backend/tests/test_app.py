"""App factory, middleware, health, formats, metrics (Req 2.1, 2.2, 3.1, 9.6, 15.1, 15.4)."""

import importlib.util
import io
import json
import os
import sys
from pathlib import Path

import pytest
from api.app import create_app
from api.auth import AuthenticationError, UserIdentity
from api.settings import load_settings
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

ENV = {
    "DATABASE_URL": "postgresql://u@localhost/db",
    "REDIS_URL": "redis://localhost:6379/0",
    "TOKEN_ISSUER": "https://issuer.invalid/",
    "TOKEN_AUDIENCE": "aud",
    "TOKEN_JWKS_URL": "https://issuer.invalid/jwks.json",
    "S3_BUCKET": "bucket",
    "DEBUG": "true",
    "RATE_LIMIT_ANON_PER_MIN": "3",
    "RATE_LIMIT_USER_PER_MIN": "5",
}


class FakeVerifier:
    """Accepts tokens ``user-<name>`` and rejects everything else."""

    def verify(self, token: str | None) -> UserIdentity:
        if not token:
            raise AuthenticationError("token_missing", "Access token is required.")
        if not token.startswith("user-"):
            raise AuthenticationError("token_invalid_signature", "Token signature is invalid.")
        return UserIdentity(sub=token)


class MemoryRedis:
    """The Redis commands the app issues, backed by a dict."""

    def __init__(self, fail: bool = False) -> None:
        self.counts: dict[str, int] = {}
        self.fail = fail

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


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return load_settings()


def _client(settings, *, redis=None, checks=None, stream=None) -> TestClient:  # noqa: ANN001
    app = create_app(
        settings,
        verifier=FakeVerifier(),  # type: ignore[arg-type]
        redis_client=redis or MemoryRedis(),  # type: ignore[arg-type]
        readiness_checks=checks or {"database": _ok, "redis": _ok, "object_store": _ok},
        log_stream=stream or io.StringIO(),
    )
    return TestClient(app)


def _auth(name: str = "a") -> dict[str, str]:
    return {"Authorization": f"Bearer user-{name}"}


def test_live_needs_no_token_and_sets_request_id(settings) -> None:  # noqa: ANN001
    response = _client(settings).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": None}
    assert len(response.headers["X-Request-ID"]) == 32


def test_inbound_request_id_is_echoed_and_logged(settings) -> None:  # noqa: ANN001
    stream = io.StringIO()
    response = _client(settings, stream=stream).get(
        "/health/live", headers={"X-Request-ID": "abc-123"}
    )
    assert response.headers["X-Request-ID"] == "abc-123"
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    access = [r for r in records if r["message"] == "request"]
    assert access and all(r["request_id"] == "abc-123" for r in access)
    assert access[0]["status"] == 200 and access[0]["service"] == "api"


def test_unsafe_inbound_request_id_is_replaced(settings) -> None:  # noqa: ANN001
    response = _client(settings).get("/health/live", headers={"X-Request-ID": "bad id\t{x}"})
    assert response.headers["X-Request-ID"] != "bad id\t{x}"
    assert len(response.headers["X-Request-ID"]) == 32


def test_ready_ok_when_all_checks_pass(settings) -> None:  # noqa: ANN001
    response = _client(settings).get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"] == {
        "database": "ok",
        "redis": "ok",
        "object_store": "ok",
    }


@pytest.mark.parametrize("broken", ["database", "redis", "object_store"])
def test_ready_503_when_any_dependency_is_down(settings, broken: str) -> None:  # noqa: ANN001
    checks = {"database": _ok, "redis": _ok, "object_store": _ok, broken: _down}
    response = _client(settings, checks=checks).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][broken] == "unavailable"
    assert "X-Request-ID" in response.headers


def test_formats_requires_token_with_json_401(settings) -> None:  # noqa: ANN001
    client = _client(settings)
    missing = client.get("/formats")
    assert missing.status_code == 401
    assert missing.json()["code"] == "token_missing"
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert "X-Request-ID" in missing.headers
    bad = client.get("/formats", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401
    assert bad.json()["code"] == "token_invalid_signature"
    assert bad.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'


def test_formats_lists_wav_for_authenticated_user(settings) -> None:  # noqa: ANN001
    response = _client(settings).get("/formats", headers=_auth())
    assert response.status_code == 200
    names = [item["name"] for item in response.json()["formats"]]
    assert "wav" in [n.lower() for n in names]


def test_openapi_is_public_and_docs_are_off(settings) -> None:  # noqa: ANN001
    client = _client(settings)
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 404


def test_anonymous_requests_limited_per_ip_then_429(settings) -> None:  # noqa: ANN001
    client = _client(settings)
    assert [client.get("/openapi.json").status_code for _ in range(3)] == [200] * 3
    limited = client.get("/openapi.json")
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    assert limited.json()["code"] == "rate_limited"
    assert "X-Request-ID" in limited.headers


def test_exempt_health_paths_never_429_and_openapi_is_still_limited(settings) -> None:  # noqa: ANN001
    redis = MemoryRedis()
    client = _client(settings, redis=redis)
    for path in ("/health/live", "/health/ready"):
        assert [client.get(path).status_code for _ in range(10)] == [200] * 10
    assert redis.counts == {}
    assert [client.get("/openapi.json").status_code for _ in range(3)] == [200] * 3
    assert client.get("/openapi.json").status_code == 429
    assert client.get("/health/live").status_code == 200


def test_exempt_paths_come_from_the_setting(settings, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("RATE_LIMIT_EXEMPT_PATHS", "/openapi.json")
    client = _client(load_settings())
    assert [client.get("/openapi.json").status_code for _ in range(5)] == [200] * 5
    assert [client.get("/health/live").status_code for _ in range(3)] == [200] * 3
    assert client.get("/health/live").status_code == 429


def test_user_limit_is_separate_from_anonymous_limit(settings) -> None:  # noqa: ANN001
    client = _client(settings)
    for _ in range(3):
        client.get("/openapi.json")
    assert client.get("/openapi.json").status_code == 429
    assert [client.get("/formats", headers=_auth()).status_code for _ in range(5)] == [200] * 5
    assert client.get("/formats", headers=_auth()).status_code == 429
    assert client.get("/formats", headers=_auth("other")).status_code == 200


def test_rate_limiter_fails_open_when_redis_is_down(settings) -> None:  # noqa: ANN001
    stream = io.StringIO()
    client = _client(settings, redis=MemoryRedis(fail=True), stream=stream)
    assert [client.get("/openapi.json").status_code for _ in range(6)] == [200] * 6
    assert "rate limiter backend unavailable" in stream.getvalue()
    metrics = client.get("/metrics", headers=_auth()).text
    assert "rate_limit_backend_failures_total 7" in metrics


def test_metrics_need_a_token_and_count_requests(settings) -> None:  # noqa: ANN001
    client = _client(settings)
    assert client.get("/metrics").status_code == 401
    client.get("/health/live")
    response = client.get("/metrics", headers=_auth())
    assert response.status_code == 200
    body = response.text
    assert 'http_requests_total{method="GET",route="/health/live",status="200"} 1' in body
    assert 'http_requests_total{method="GET",route="/metrics",status="401"} 1' in body
    assert "http_request_duration_seconds_count" in body


def test_unhandled_error_gets_500_json_and_request_id(settings) -> None:  # noqa: ANN001
    app = create_app(
        settings,
        verifier=FakeVerifier(),  # type: ignore[arg-type]
        redis_client=MemoryRedis(),  # type: ignore[arg-type]
        readiness_checks={},
        log_stream=io.StringIO(),
    )

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    response = TestClient(app).get("/boom")
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "secret detail" not in response.text
    assert "X-Request-ID" in response.headers


def test_committed_openapi_matches_generated_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "environ", os.environ.copy())  # the script rewrites the environment
    root = Path(__file__).resolve().parents[2]
    script = root / "scripts" / "export_openapi.py"
    spec = importlib.util.spec_from_file_location("export_openapi", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules["export_openapi"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    try:
        assert module.main(["--check"]) == 0
    finally:
        sys.modules.pop("export_openapi", None)
