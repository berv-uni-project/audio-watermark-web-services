"""Unit and property tests for the Settings_Loader (Requirements 1.1, 1.2, 1.5, 1.8, 18.13)."""

from __future__ import annotations

import pytest
from api.settings import DEV_SECRET, ConfigurationError, load_settings
from hypothesis import given
from hypothesis import strategies as st

REQUIRED = {
    "DATABASE_URL": "postgresql+psycopg://u:p@db/app",  # noqa: S105
    "REDIS_URL": "redis://redis:6379/0",
    "TOKEN_ISSUER": "https://tenant.example/",
    "TOKEN_AUDIENCE": "api",
    "TOKEN_JWKS_URL": "https://tenant.example/.well-known/jwks.json",
    "S3_BUCKET": "bucket-from-env",
    "SECRET_KEY": "a-real-secret-value",
    "DEBUG": "false",
}


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in list(__import__("os").environ):
        if key in REQUIRED or key.startswith(("S3_", "PROFILE_", "AWS_CA", "MAX_", "LOG_")):
            monkeypatch.delenv(key)
    for key, value in REQUIRED.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


def test_defaults(env: pytest.MonkeyPatch) -> None:
    s = load_settings()
    assert s.presign_ttl_seconds == 900
    assert s.max_image_dim == 512
    assert s.rate_limit_exempt_paths == ["/health/live", "/health/ready"]
    assert {"light", "standard", "robust"} <= set(s.profiles)


@pytest.mark.parametrize("name", ["DATABASE_URL", "REDIS_URL", "S3_BUCKET", "TOKEN_ISSUER"])
def test_missing_variable_is_named(env: pytest.MonkeyPatch, name: str) -> None:
    env.delenv(name)
    with pytest.raises(ConfigurationError, match=name):
        load_settings()


def test_malformed_variable_is_named(env: pytest.MonkeyPatch) -> None:
    env.setenv("MAX_IMAGE_DIM", "abc")
    with pytest.raises(ConfigurationError, match="MAX_IMAGE_DIM"):
        load_settings()


def test_dev_secret_refused_when_not_debug(env: pytest.MonkeyPatch) -> None:
    env.setenv("SECRET_KEY", DEV_SECRET)
    with pytest.raises(ConfigurationError, match="SECRET_KEY"):
        load_settings()
    env.setenv("DEBUG", "true")
    assert load_settings().debug is True


def test_profile_override_and_error(env: pytest.MonkeyPatch) -> None:
    env.setenv("PROFILE_STANDARD_NET_BIT_RATE", "42")
    assert load_settings().profiles["standard"].net_bit_rate == 42.0
    env.setenv("PROFILE_STANDARD_NET_BIT_RATE", "x")
    with pytest.raises(ConfigurationError, match="PROFILE_STANDARD_NET_BIT_RATE"):
        load_settings()


def test_s3_endpoint_rules(env: pytest.MonkeyPatch, tmp_path) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("pem")
    env.setenv("S3_INTERNAL_ENDPOINT", "https://s3.internal.example:4443")
    with pytest.raises(ConfigurationError, match="AWS_CA_BUNDLE"):
        load_settings()
    env.setenv("AWS_CA_BUNDLE", str(tmp_path / "missing.pem"))
    with pytest.raises(ConfigurationError, match="AWS_CA_BUNDLE"):
        load_settings()
    env.setenv("AWS_CA_BUNDLE", str(ca))
    assert load_settings().s3_internal_endpoint
    env.setenv("S3_PUBLIC_ENDPOINT", "http://s3.example")
    with pytest.raises(ConfigurationError, match="S3_PUBLIC_ENDPOINT must be an https"):
        load_settings()


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "emulator"])
def test_local_hosts_refused_unless_debug(env: pytest.MonkeyPatch, tmp_path, host: str) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("pem")
    env.setenv("AWS_CA_BUNDLE", str(ca))
    env.setenv("S3_INTERNAL_ENDPOINT", f"https://{host}:4443")
    with pytest.raises(ConfigurationError, match="S3_INTERNAL_ENDPOINT"):
        load_settings()
    env.setenv("DEBUG", "true")
    assert load_settings().s3_internal_endpoint


@given(st.lists(st.from_regex(r"/[a-z]{1,8}", fullmatch=True), min_size=1, max_size=5))
def test_exempt_paths_csv_round_trip(paths: list[str]) -> None:
    import os
    from unittest import mock

    with mock.patch.dict(os.environ, {**REQUIRED, "RATE_LIMIT_EXEMPT_PATHS": ",".join(paths)}):
        assert load_settings().rate_limit_exempt_paths == paths
