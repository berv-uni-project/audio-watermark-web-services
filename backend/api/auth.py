"""Configuration-driven access token verification (Requirements 3.1 to 3.4, 3.7, 3.8).

The verifier knows nothing about a specific identity provider. Issuer, audience, JWKS location
and the subject claim name are constructor arguments, normally filled from ``Settings``.
Every failure raises ``AuthenticationError``, which carries HTTP status 401 and a
machine-readable ``code``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from urllib.request import urlopen

import jwt
from fastapi import Request
from fastapi.responses import JSONResponse

if TYPE_CHECKING:
    from api.settings import Settings

#: Largest JWKS document accepted from the network.
_MAX_JWKS_BYTES = 1024 * 1024

#: Signing algorithms accepted by default. ``none`` and symmetric algorithms are never allowed.
DEFAULT_ALGORITHMS: tuple[str, ...] = ("RS256",)

JwksFetcher = Callable[[str], Mapping[str, Any]]


class AuthenticationError(Exception):
    """Token rejected. The API maps this to HTTP 401 with ``code`` in the error body."""

    status_code = 401

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class UserIdentity:
    """Verified caller. ``sub`` is the value of the configured subject claim."""

    sub: str


def fetch_jwks(url: str, timeout: float = 5.0) -> Mapping[str, Any]:
    """Download and parse a JWKS document over http(s)."""
    if urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError("JWKS URL must be http(s)")
    with urlopen(url, timeout=timeout) as response:  # noqa: S310  # scheme checked above
        raw = response.read(_MAX_JWKS_BYTES + 1)
    if len(raw) > _MAX_JWKS_BYTES:
        raise ValueError("JWKS document too large")
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("JWKS document must be a JSON object")
    return document


class JwksCache:  # pylint: disable=too-few-public-methods
    """Signing key cache that fetches the JWKS again only when a ``kid`` is not cached."""

    def __init__(self, jwks_url: str, fetcher: JwksFetcher = fetch_jwks) -> None:
        self._url = jwks_url
        self._fetcher = fetcher
        self._keys: dict[str, Any] = {}
        self._lock = threading.Lock()

    def get_key(self, kid: str) -> Any:
        """Return the key for ``kid``. Raises ``AuthenticationError`` if it cannot be found."""
        with self._lock:
            key = self._keys.get(kid)
            if key is not None:
                return key
            self._refresh()
            key = self._keys.get(kid)
        if key is None:
            raise AuthenticationError("token_unknown_key", "Signing key not found.")
        return key

    def _refresh(self) -> None:
        try:
            document = self._fetcher(self._url)
            entries = document["keys"]
            if not isinstance(entries, list):
                raise TypeError("keys must be a list")
        except Exception as exc:  # noqa: BLE001  # any fetch or parse failure is a 401
            raise AuthenticationError(
                "jwks_unavailable", "Signing keys could not be retrieved."
            ) from exc
        keys: dict[str, Any] = {}
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("kid"), str):
                continue
            if entry.get("use", "sig") != "sig":
                continue
            try:
                keys[entry["kid"]] = jwt.PyJWK(entry).key
            except jwt.PyJWTError:
                continue
        self._keys = keys


class TokenVerifier:
    """Verify signature, issuer, audience and expiry of an access token."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        issuer: str,
        audience: str,
        jwks_url: str,
        subject_claim: str = "sub",
        *,
        algorithms: Sequence[str] = DEFAULT_ALGORITHMS,
        leeway_seconds: int = 0,
        fetcher: JwksFetcher = fetch_jwks,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._subject_claim = subject_claim
        self._algorithms = list(algorithms)
        self._leeway = leeway_seconds
        self._cache = JwksCache(jwks_url, fetcher)

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> TokenVerifier:
        """Build a verifier from the ``TOKEN_*`` settings."""
        return cls(
            issuer=settings.token_issuer,
            audience=settings.token_audience,
            jwks_url=settings.token_jwks_url,
            subject_claim=settings.token_subject_claim,
            **kwargs,
        )

    def verify(self, token: str | None) -> UserIdentity:
        """Return the identity for a valid token, or raise ``AuthenticationError``."""
        if not token or not token.strip():
            raise AuthenticationError("token_missing", "Access token is required.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AuthenticationError("token_malformed", "Access token is malformed.") from None
        if header.get("alg") not in self._algorithms:
            raise AuthenticationError(
                "token_invalid_algorithm", "Token signing algorithm is not accepted."
            )
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise AuthenticationError("token_malformed", "Access token has no key identifier.")

        key = self._cache.get_key(kid)
        claims = self._decode(token, key)

        subject = claims.get(self._subject_claim)
        if not isinstance(subject, str) or not subject:
            raise AuthenticationError("token_invalid_claims", "Subject claim is missing.")
        return UserIdentity(sub=subject)

    def _decode(self, token: str, key: Any) -> dict[str, Any]:
        try:
            return jwt.decode(
                token,
                key,
                algorithms=self._algorithms,
                issuer=self._issuer,
                audience=self._audience,
                leeway=self._leeway,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.ExpiredSignatureError:
            raise AuthenticationError("token_expired", "Access token has expired.") from None
        except jwt.InvalidSignatureError:
            raise AuthenticationError(
                "token_invalid_signature", "Token signature is invalid."
            ) from None
        except jwt.InvalidIssuerError:
            raise AuthenticationError("token_invalid_issuer", "Token issuer is invalid.") from None
        except jwt.InvalidAudienceError:
            raise AuthenticationError(
                "token_invalid_audience", "Token audience is invalid."
            ) from None
        except jwt.MissingRequiredClaimError:
            raise AuthenticationError(
                "token_invalid_claims", "Token is missing a required claim."
            ) from None
        except jwt.ImmatureSignatureError:
            raise AuthenticationError("token_not_yet_valid", "Token is not yet valid.") from None
        except jwt.InvalidAlgorithmError:
            raise AuthenticationError(
                "token_invalid_algorithm", "Token signing algorithm is not accepted."
            ) from None
        except jwt.PyJWTError:
            raise AuthenticationError("token_invalid", "Access token is invalid.") from None


# ---------------------------------------------------------------------------------------------
# FastAPI wiring (Requirements 3.1, 3.3)
# ---------------------------------------------------------------------------------------------

#: Request-state attribute names. The rate-limit middleware verifies the bearer token once and
#: stores the outcome, so that ``get_current_user`` does not verify it a second time.
STATE_IDENTITY = "identity"
STATE_AUTH_ERROR = "auth_error"


def bearer_token(request: Request) -> str | None:
    """Return the token of an ``Authorization: Bearer <token>`` header, else None."""
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def authenticate(request: Request, verifier: TokenVerifier) -> UserIdentity | None:
    """Verify the request's token (blocking) and cache the outcome on ``request.state``.

    Returns the identity, or None when the token is missing or rejected. The rejection is kept in
    ``request.state.auth_error`` for ``get_current_user`` to raise.
    """
    try:
        identity = verifier.verify(bearer_token(request))
    except AuthenticationError as exc:
        setattr(request.state, STATE_AUTH_ERROR, exc)
        return None
    setattr(request.state, STATE_IDENTITY, identity)
    return identity


def get_current_user(request: Request) -> UserIdentity:
    """FastAPI dependency: the verified caller, or ``AuthenticationError`` (HTTP 401).

    The app's rate-limit middleware has normally verified the token already. When it has not
    (for example in a test app without that middleware) the verifier on ``app.state`` is used.
    """
    identity = getattr(request.state, STATE_IDENTITY, None)
    if identity is not None:
        return identity
    error = getattr(request.state, STATE_AUTH_ERROR, None)
    if error is not None:
        raise error
    verifier: TokenVerifier = request.app.state.verifier
    identity = authenticate(request, verifier)
    if identity is None:
        raise getattr(request.state, STATE_AUTH_ERROR)
    return identity


async def authentication_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """FastAPI exception handler: HTTP 401 with a JSON body and ``WWW-Authenticate``."""
    if not isinstance(exc, AuthenticationError):
        raise exc
    # RFC 6750: a request without credentials gets a bare challenge, a rejected token an error.
    challenge = "Bearer" if exc.code == "token_missing" else 'Bearer error="invalid_token"'
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
        headers={"WWW-Authenticate": challenge},
    )
