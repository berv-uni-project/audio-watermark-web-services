"""Property test for storage endpoint separation.

Feature: watermark-platform-modernisation, Property 39: Pre-signed URLs use the public endpoint
and internal calls use the internal endpoint

**Validates: Requirements 18.13, 18.14**

No network is used. Pre-signing is local, and ``head``/``delete`` requests are intercepted by a
botocore ``before-send`` hook that records the request and returns a canned response.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from api.storage import Storage
from botocore.awsrequest import AWSResponse
from hypothesis import assume, given, settings
from hypothesis import strategies as st

_LABEL = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=3, max_size=10)
_HOST = st.builds(lambda a, b: f"{a}.{b}.test", _LABEL, _LABEL)
_PORT = st.integers(min_value=1024, max_value=65535)
_ENDPOINT = st.builds(lambda h, p: (h, p, f"https://{h}:{p}"), _HOST, _PORT)
_BUCKET = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=3, max_size=30).filter(
    lambda s: not s.startswith("-") and not s.endswith("-")
)
_KEY = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789/_.-", min_size=1, max_size=60)


class _Response:
    """Minimal canned S3 response for the intercepted calls."""

    @staticmethod
    def build(request: object) -> AWSResponse:
        method = getattr(request, "method", "")
        headers = {"Content-Length": "7", "ETag": '"abc"', "Content-Type": "audio/wav"}
        status = 200 if method == "HEAD" else 204
        return AWSResponse(getattr(request, "url", ""), status, headers, _EmptyBody())


class _EmptyBody:
    """Raw body stub exposing the ``stream``/``read`` interface botocore expects."""

    def read(self, *_args: object, **_kwargs: object) -> bytes:
        return b""

    def stream(self, *_args: object, **_kwargs: object):  # noqa: ANN201
        yield b""


def _capture(storage: Storage) -> list[object]:
    sent: list[object] = []

    def hook(request: object, **_kwargs: object) -> AWSResponse:
        sent.append(request)
        return _Response.build(request)

    # pylint: disable=protected-access
    storage._internal.meta.events.register("before-send.s3", hook)
    storage._signer.meta.events.register(
        "before-send.s3", lambda **_k: (_ for _ in ()).throw(AssertionError("signer sent"))
    )
    return sent


@settings(max_examples=100, deadline=None)
@given(internal=_ENDPOINT, public=_ENDPOINT, bucket=_BUCKET, key=_KEY)
def test_presign_uses_public_and_internal_calls_use_internal(
    internal: tuple[str, int, str], public: tuple[str, int, str], bucket: str, key: str
) -> None:
    """Feature: watermark-platform-modernisation, Property 39: endpoint separation."""
    internal_host, internal_port, internal_url = internal
    public_host, public_port, public_url = public
    assume(internal_host != public_host)
    assume(internal_host not in public_host and public_host not in internal_host)

    storage = Storage(
        bucket,
        internal_endpoint=internal_url,
        public_endpoint=public_url,
        access_key_id="AKIAEXAMPLE",
        secret_access_key="secret-example",  # noqa: S106
    )

    for url in (storage.presign_put(key, content_type="audio/wav"), storage.presign_get(key)):
        parts = urlsplit(url)
        assert parts.scheme == "https"
        assert parts.hostname == public_host
        assert parts.port == public_port
        assert internal_host not in url

    sent = _capture(storage)
    storage.head(key)
    storage.delete(key)
    assert len(sent) == 2
    for request in sent:
        parts = urlsplit(request.url)  # type: ignore[attr-defined]
        assert parts.hostname == internal_host
        assert parts.port == internal_port
        assert public_host not in request.url  # type: ignore[attr-defined]
