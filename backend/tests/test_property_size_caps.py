"""Property test for the per-asset-type upload size caps.

Feature: watermark-platform-modernisation, Property 19: Upload size caps are enforced per asset type

**Validates: Requirements 4.5, 16.12**

For any object and its applicable maximum (audio: ``MAX_AUDIO_BYTES``, image: ``MAX_IMAGE_BYTES``,
Reference_Mode image: ``MAX_REFERENCE_IMAGE_BYTES``), the API rejects it with HTTP 413 if and only
if its size exceeds that maximum. The checks run directly and through ``POST /uploads``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator

import pytest
from api.app import create_app
from api.errors import ApiError
from api.settings import load_settings
from api.storage import Storage
from api.validation import check_audio_size, check_image_size
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok

_CAPS = {"MAX_AUDIO_BYTES": 1000, "MAX_IMAGE_BYTES": 200, "MAX_REFERENCE_IMAGE_BYTES": 2000}
_CREDS = {"access_key_id": "AKIATESTKEY", "secret_access_key": "secret"}  # noqa: S106


def _size(limit: int) -> st.SearchStrategy[int]:
    """Sizes on both sides of the limit, with the boundary values over-represented."""
    return st.one_of(
        st.integers(min_value=1, max_value=limit * 2 + 8),
        st.sampled_from([1, limit - 1, limit, limit + 1]).filter(lambda n: n >= 1),
    )


@st.composite
def _limit_and_size(draw: st.DrawFn) -> tuple[int, int]:
    limit = draw(st.integers(min_value=1, max_value=10_000_000))
    return limit, draw(_size(limit))


def _config(limits: dict[str, int]):  # noqa: ANN202
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {**ENV, **{k: str(v) for k, v in limits.items()}}.items():
            patch.setenv(name, value)
        return load_settings()


def _assert_413_iff_over(call, size: int, limit: int) -> None:  # noqa: ANN001
    try:
        call()
    except ApiError as exc:
        assert size > limit
        assert exc.status_code == 413
    else:
        assert size <= limit


@settings(max_examples=100, deadline=None)
@given(case=_limit_and_size(), reference=st.booleans())
def test_check_functions_reject_iff_size_exceeds_cap(
    case: tuple[int, int], reference: bool
) -> None:
    limit, size = case
    audio_config = _config({"MAX_AUDIO_BYTES": limit})
    _assert_413_iff_over(lambda: check_audio_size(audio_config, size), size, limit)

    name = "MAX_REFERENCE_IMAGE_BYTES" if reference else "MAX_IMAGE_BYTES"
    image_config = _config({name: limit})
    _assert_413_iff_over(
        lambda: check_image_size(image_config, size, reference=reference), size, limit
    )


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with pytest.MonkeyPatch.context():
        config = _config(
            {**_CAPS, "RATE_LIMIT_ANON_PER_MIN": 100000, "RATE_LIMIT_USER_PER_MIN": 100000}
        )
        app = create_app(
            config,
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            storage=Storage(  # type: ignore[arg-type]
                "bucket", public_endpoint="https://pub.invalid:4566", **_CREDS
            ),
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
        )
        yield TestClient(app)


_KINDS = {
    "audio": _CAPS["MAX_AUDIO_BYTES"],
    "image": _CAPS["MAX_IMAGE_BYTES"],
    "reference_image": _CAPS["MAX_REFERENCE_IMAGE_BYTES"],
}


@settings(max_examples=100, deadline=None)
@given(data=st.data(), kind=st.sampled_from(sorted(_KINDS)))
def test_uploads_endpoint_returns_413_iff_size_exceeds_the_cap_for_its_kind(
    client: TestClient, data: st.DataObject, kind: str
) -> None:
    limit = _KINDS[kind]
    size = data.draw(_size(limit))
    body: dict[str, object] = {"kind": kind, "size": size}
    if kind == "audio":
        body["content_type"] = "audio/wav"
    response = client.post("/uploads", json=body, headers=_auth())
    if size > limit:
        assert response.status_code == 413
    else:
        assert response.status_code == 200
