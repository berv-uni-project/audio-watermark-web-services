"""TokenVerifier tests with locally generated keys and a fake JWKS.

**Validates: Requirements 3.2, 3.3, 3.4, 3.7, 3.8**
"""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest
from api.auth import AuthenticationError, TokenVerifier, UserIdentity
from cryptography.hazmat.primitives.asymmetric import rsa
from hypothesis import given, settings
from hypothesis import strategies as st

ISSUER = "https://issuer.example/"
AUDIENCE = "api://watermark"
URL = "https://issuer.example/jwks.json"


def _make_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEYS = {f"k{i}": _make_key() for i in range(3)}
OTHER_KEY = _make_key()


def _jwk(kid: str, key: Any) -> dict[str, Any]:
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**data, "kid": kid, "use": "sig", "alg": "RS256"}


class FakeJwks:
    def __init__(self, kids: list[str]) -> None:
        self.kids = kids
        self.calls = 0

    def __call__(self, url: str) -> dict[str, Any]:
        assert url == URL
        self.calls += 1
        return {"keys": [_jwk(k, KEYS[k]) for k in self.kids]}


def _token(kid: str = "k0", key: Any = None, **overrides: Any) -> str:
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": int(time.time()) + 300,
        "sub": "user-1",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key or KEYS[kid], algorithm="RS256", headers={"kid": kid})


def _verifier(fetcher: FakeJwks, **kwargs: Any) -> TokenVerifier:
    return TokenVerifier(ISSUER, AUDIENCE, URL, fetcher=fetcher, **kwargs)


def _code(verifier: TokenVerifier, token: str | None) -> str:
    with pytest.raises(AuthenticationError) as info:
        verifier.verify(token)
    assert info.value.status_code == 401
    return info.value.code


def test_valid_token_returns_identity() -> None:
    assert _verifier(FakeJwks(["k0"])).verify(_token()) == UserIdentity("user-1")


def test_custom_subject_claim() -> None:
    verifier = _verifier(FakeJwks(["k0"]), subject_claim="uid")
    assert verifier.verify(_token(uid="abc")) == UserIdentity("abc")
    assert _code(verifier, _token()) == "token_invalid_claims"


@pytest.mark.parametrize(
    ("token", "code"),
    [
        (None, "token_missing"),
        ("", "token_missing"),
        ("not-a-jwt", "token_malformed"),
        (_token(exp=int(time.time()) - 60), "token_expired"),
        (_token(iss="https://evil.example/"), "token_invalid_issuer"),
        (_token(aud="other"), "token_invalid_audience"),
        (_token(aud=None), "token_invalid_claims"),
        (_token(exp=None), "token_invalid_claims"),
        (_token(sub=None), "token_invalid_claims"),
        (_token(key=OTHER_KEY), "token_invalid_signature"),
        (_token(kid="k1"), "token_unknown_key"),
    ],
)
def test_rejections_have_machine_codes(token: str | None, code: str) -> None:
    assert _code(_verifier(FakeJwks(["k0"])), token) == code


def test_unsigned_and_symmetric_algorithms_rejected() -> None:
    verifier = _verifier(FakeJwks(["k0"]))
    claims = {"iss": ISSUER, "aud": AUDIENCE, "exp": int(time.time()) + 60, "sub": "u"}
    unsigned = jwt.encode(claims, None, algorithm="none", headers={"kid": "k0"})
    hs = jwt.encode(claims, "s" * 40, algorithm="HS256", headers={"kid": "k0"})
    assert _code(verifier, unsigned) == "token_invalid_algorithm"
    assert _code(verifier, hs) == "token_invalid_algorithm"


def test_jwks_failure_is_401() -> None:
    def broken(_url: str) -> dict[str, Any]:
        raise OSError("down")

    verifier = TokenVerifier(ISSUER, AUDIENCE, URL, fetcher=broken)
    assert _code(verifier, _token()) == "jwks_unavailable"


def test_refetch_picks_up_rotated_key() -> None:
    fake = FakeJwks(["k0"])
    verifier = _verifier(fake)
    verifier.verify(_token("k0"))
    fake.kids = ["k0", "k1"]
    assert verifier.verify(_token("k1")).sub == "user-1"
    assert fake.calls == 2


@settings(max_examples=40, deadline=None)
@given(sequence=st.lists(st.sampled_from(["k0", "k1", "k2", "bad"]), min_size=1, max_size=12))
def test_property_jwks_refetch_only_on_unknown_kid(sequence: list[str]) -> None:
    """Property 29: fetch again if and only if the kid is not already cached."""
    fake = FakeJwks(["k0", "k1", "k2"])
    verifier = _verifier(fake)
    cached: set[str] = set()
    expected = 0
    for kid in sequence:
        if kid == "bad":
            token = jwt.encode(
                {"iss": ISSUER, "aud": AUDIENCE, "exp": int(time.time()) + 60, "sub": "u"},
                KEYS["k0"],
                algorithm="RS256",
                headers={"kid": "bad"},
            )
        else:
            token = _token(kid)
        if kid not in cached:
            expected += 1
            cached = {"k0", "k1", "k2"}
        try:
            verifier.verify(token)
        except AuthenticationError as exc:
            assert kid == "bad"
            assert exc.code == "token_unknown_key"
        assert fake.calls == expected
