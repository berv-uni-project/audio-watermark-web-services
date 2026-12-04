"""Property test for the Settings_Loader (Requirement 1.2)."""

from __future__ import annotations

import os
from unittest import mock

from api.settings import ConfigurationError, load_settings
from hypothesis import given, settings
from hypothesis import strategies as st

VALID_ENV = {
    "DATABASE_URL": "postgresql+psycopg://u:p@db/app",  # noqa: S105
    "REDIS_URL": "redis://redis:6379/0",
    "TOKEN_ISSUER": "https://tenant.example/",
    "TOKEN_AUDIENCE": "api",
    "TOKEN_JWKS_URL": "https://tenant.example/.well-known/jwks.json",
    "S3_BUCKET": "bucket-from-env",
    "SECRET_KEY": "a-real-secret-value",
    "DEBUG": "false",
}

REQUIRED = (
    "DATABASE_URL",
    "REDIS_URL",
    "TOKEN_ISSUER",
    "TOKEN_AUDIENCE",
    "TOKEN_JWKS_URL",
    "S3_BUCKET",
)

#: Malformed values per variable, drawn from several kinds of invalid input.
_NOT_INT = st.text(alphabet="abcxyz!-. ", min_size=1, max_size=8)
_NON_POSITIVE = st.integers(max_value=0).map(str)
_BAD_INT = st.one_of(_NOT_INT, _NON_POSITIVE)
MALFORMED: dict[str, st.SearchStrategy[str]] = {
    "DATABASE_URL": st.one_of(st.just(""), st.text(alphabet="abc /", max_size=10)),
    "REDIS_URL": st.sampled_from(["", "http://host/0", "host:6379", "nonsense"]),
    "TOKEN_ISSUER": st.sampled_from(["", "ftp://issuer", "issuer-without-scheme"]),
    "TOKEN_AUDIENCE": st.just(""),
    "TOKEN_JWKS_URL": st.sampled_from(["", "ftp://jwks", "jwks.json"]),
    "S3_BUCKET": st.just(""),
    "DEBUG": st.sampled_from(["maybe", "2", "yesno", "tru"]),
    "LOG_LEVEL": st.sampled_from(["LOUD", "", "trace", "42"]),
    "PRESIGN_TTL_SECONDS": st.one_of(_BAD_INT, st.just("604801")),
    "RETENTION_DAYS": _BAD_INT,
    "LIFECYCLE_DAYS": _BAD_INT,
    "MAX_AUDIO_BYTES": _BAD_INT,
    "MAX_IMAGE_BYTES": _BAD_INT,
    "MAX_IMAGE_DIM": _BAD_INT,
    "MAX_REFERENCE_IMAGE_BYTES": _BAD_INT,
    "RATE_LIMIT_USER_PER_MIN": _BAD_INT,
    "RATE_LIMIT_ANON_PER_MIN": _BAD_INT,
    "JOB_TIMEOUT_SECONDS": _BAD_INT,
}


def _load(env: dict[str, str]) -> object:
    with mock.patch.dict(os.environ, env, clear=True):
        return load_settings()


# Feature: watermark-platform-modernisation, Property 37: Startup fails on missing or malformed
# configuration, naming the variable
# **Validates: Requirements 1.2**
@settings(max_examples=100, deadline=None)
@given(
    missing=st.sets(st.sampled_from(REQUIRED), max_size=len(REQUIRED)),
    data=st.data(),
)
def test_startup_fails_naming_variable(missing: set[str], data: st.DataObject) -> None:
    malformed_names = data.draw(
        st.sets(st.sampled_from(sorted(set(MALFORMED) - missing)), max_size=3)
    )
    env = {k: v for k, v in VALID_ENV.items() if k not in missing}
    for name in malformed_names:
        env[name] = data.draw(MALFORMED[name])

    affected = missing | malformed_names
    if not affected:
        assert _load(env) is not None
        return

    with mock.patch.dict(os.environ, env, clear=True):
        try:
            load_settings()
        except ConfigurationError as exc:
            message = str(exc)
        else:
            raise AssertionError(f"startup succeeded with affected variables {sorted(affected)}")
    for name in affected:
        assert name in message, f"{name} not named in: {message}"
