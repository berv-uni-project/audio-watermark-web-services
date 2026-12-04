"""Property test for token verification with locally generated keys and a fake JWKS."""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
from api.auth import AuthenticationError, TokenVerifier
from cryptography.hazmat.primitives.asymmetric import rsa
from hypothesis import given, settings
from hypothesis import strategies as st

ISSUER = "https://issuer.example/"
AUDIENCE = "api://watermark"
URL = "https://issuer.example/jwks.json"

KEYS = {f"k{i}": rsa.generate_private_key(public_exponent=65537, key_size=2048) for i in range(3)}
FOREIGN_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

REJECT_CODES = {
    "token_invalid_signature",
    "token_invalid_issuer",
    "token_invalid_audience",
    "token_expired",
    "token_unknown_key",
}


def _jwk(kid: str) -> dict[str, Any]:
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEYS[kid].public_key()))
    return {**data, "kid": kid, "use": "sig", "alg": "RS256"}


# Feature: watermark-platform-modernisation, Property 28: Token verification matches all four checks
# **Validates: Requirements 3.2, 3.3**
@settings(max_examples=100, deadline=None)
@given(
    kid=st.sampled_from(sorted(KEYS)),
    published=st.sets(st.sampled_from(sorted(KEYS))),
    signed_by_kid_key=st.booleans(),
    issuer_ok=st.booleans(),
    audience_ok=st.booleans(),
    expiry_offset=st.integers(min_value=-86_400, max_value=86_400).filter(lambda n: abs(n) > 5),
    subject=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=40
    ),
)
def test_token_accepted_iff_all_four_checks_pass(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    kid: str,
    published: set[str],
    signed_by_kid_key: bool,
    issuer_ok: bool,
    audience_ok: bool,
    expiry_offset: int,
    subject: str,
) -> None:
    """Accept iff signature, issuer, audience and expiry all pass; otherwise 401 with a code."""
    claims = {
        "iss": ISSUER if issuer_ok else "https://evil.example/",
        "aud": AUDIENCE if audience_ok else "api://other",
        "exp": int(time.time()) + expiry_offset,
        "sub": subject,
    }
    key = KEYS[kid] if signed_by_kid_key else FOREIGN_KEY
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})

    def fetcher(url: str) -> dict[str, Any]:
        assert url == URL
        return {"keys": [_jwk(k) for k in sorted(published)]}

    verifier = TokenVerifier(ISSUER, AUDIENCE, URL, fetcher=fetcher)

    # Signature passes only if the key set holds the signing key for this kid.
    signature_ok = kid in published and signed_by_kid_key
    expiry_ok = expiry_offset > 0
    should_accept = signature_ok and issuer_ok and audience_ok and expiry_ok

    try:
        identity = verifier.verify(token)
    except AuthenticationError as exc:
        assert not should_accept
        assert exc.status_code == 401
        assert exc.code in REJECT_CODES
    else:
        assert should_accept
        assert identity.sub == subject
