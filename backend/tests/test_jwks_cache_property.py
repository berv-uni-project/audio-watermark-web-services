"""Property test for the JWKS cache (Requirement 3.8)."""

from __future__ import annotations

import json
from typing import Any

import jwt
import pytest
from api.auth import AuthenticationError, JwksCache
from cryptography.hazmat.primitives.asymmetric import rsa
from hypothesis import given, settings
from hypothesis import strategies as st

URL = "https://issuer.example/.well-known/jwks.json"
KIDS = ["k0", "k1", "k2", "k3", "k4"]

_PUBLIC_JWK: dict[str, Any] = json.loads(
    jwt.algorithms.RSAAlgorithm.to_jwk(
        rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    )
)


class CountingJwks:  # pylint: disable=too-few-public-methods
    """Fetcher serving a mutable set of key ids and counting every call."""

    def __init__(self, published: set[str]) -> None:
        self.published = set(published)
        self.calls = 0

    def __call__(self, url: str) -> dict[str, Any]:
        assert url == URL
        self.calls += 1
        keys = [
            {**_PUBLIC_JWK, "kid": kid, "use": "sig", "alg": "RS256"}
            for kid in sorted(self.published)
        ]
        return {"keys": keys}


_kids = st.sampled_from([*KIDS, "unknown-a", "unknown-b"])
_operations = st.one_of(
    st.tuples(st.just("get"), _kids),
    st.tuples(st.just("publish"), st.frozensets(st.sampled_from(KIDS))),
)


# Feature: watermark-platform-modernisation, Property 29: JWKS cache refetches only on an
# unknown key id
# Validates: Requirements 3.8
@settings(max_examples=200, deadline=None)
@given(
    initial=st.frozensets(st.sampled_from(KIDS)),
    operations=st.lists(_operations, min_size=1, max_size=30),
)
def test_property_29_refetch_only_on_unknown_kid(
    initial: frozenset[str], operations: list[tuple[str, Any]]
) -> None:
    """For any sequence of kid lookups, the JWKS is fetched again iff the kid is not cached."""
    fetcher = CountingJwks(set(initial))
    cache = JwksCache(URL, fetcher)
    model_cache: set[str] = set()  # kids held by the cache, per the model
    expected_calls = 0

    for action, value in operations:
        if action == "publish":
            # Provider rotates keys. The cache must not notice until it sees an unknown kid.
            fetcher.published = set(value)
            assert fetcher.calls == expected_calls
            continue

        kid: str = value
        should_fetch = kid not in model_cache
        if should_fetch:
            expected_calls += 1
            model_cache = set(fetcher.published)

        if kid in model_cache:
            assert cache.get_key(kid) is not None
        else:
            with pytest.raises(AuthenticationError) as info:
                cache.get_key(kid)
            assert info.value.code == "token_unknown_key"

        assert fetcher.calls == expected_calls
