"""Property test for pre-signed URL expiry.

Feature: watermark-platform-modernisation, Property 25: Pre-signed URL expiry matches configuration

**Validates: Requirements 4.2**

Signing is local, so no network call is made.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from api.storage import DEFAULT_PRESIGN_TTL_SECONDS, Storage
from hypothesis import given, settings
from hypothesis import strategies as st

_ENDPOINT = "http://localhost:9000"
_MAX_SIGV4_TTL = 604800

_keys = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789/_-.", min_size=1, max_size=40)
_content_types = st.sampled_from([None, "audio/wav", "audio/flac", "audio/mpeg"])


def _storage(**kwargs: int) -> Storage:
    return Storage(
        "test-bucket",
        internal_endpoint=_ENDPOINT,
        public_endpoint=_ENDPOINT,
        access_key_id="test-access-key",
        secret_access_key="test-secret-key",  # noqa: S106
        **kwargs,
    )


def _expires(url: str) -> int:
    return int(parse_qs(urlparse(url).query)["X-Amz-Expires"][0])


@settings(max_examples=100, deadline=None)
@given(ttl=st.integers(min_value=1, max_value=_MAX_SIGV4_TTL), key=_keys, ctype=_content_types)
def test_presigned_urls_carry_configured_ttl(ttl: int, key: str, ctype: str | None) -> None:
    storage = _storage(ttl_seconds=ttl)
    assert _expires(storage.presign_put(key, content_type=ctype)) == ttl
    assert _expires(storage.presign_get(key)) == ttl


@settings(max_examples=100, deadline=None)
@given(key=_keys)
def test_presigned_urls_default_ttl_is_900(key: str) -> None:
    storage = _storage()
    assert DEFAULT_PRESIGN_TTL_SECONDS == 900
    assert _expires(storage.presign_put(key)) == 900
    assert _expires(storage.presign_get(key)) == 900
