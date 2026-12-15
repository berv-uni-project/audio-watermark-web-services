"""Property test for the image dimension cap.

Feature: watermark-platform-modernisation, Property 20: Image dimension cap is enforced

**Validates: Requirements 16.11**

The API rejects an image with HTTP 422 if and only if its width or height exceeds the configured
maximum dimension. The check is exercised directly and through ``POST /capacity``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator

import pytest
from api.app import create_app
from api.errors import ApiError
from api.settings import load_settings
from api.validation import check_image_dimensions
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok

_MAX_DIM = 64

_limits = st.integers(min_value=1, max_value=2048)


def _side(limit: int) -> st.SearchStrategy[int]:
    """Sides on both sides of the limit, with the boundary values over-represented."""
    return st.one_of(
        st.integers(min_value=1, max_value=limit * 2 + 8),
        st.sampled_from([1, limit - 1, limit, limit + 1]).filter(lambda n: n >= 1),
    )


@st.composite
def _case(draw: st.DrawFn) -> tuple[int, int, int]:
    limit = draw(_limits)
    return limit, draw(_side(limit)), draw(_side(limit))


def _settings_for(monkeypatch: pytest.MonkeyPatch, limit: int):  # noqa: ANN202
    for name, value in {**ENV, "MAX_IMAGE_DIM": str(limit)}.items():
        monkeypatch.setenv(name, value)
    return load_settings()


@settings(max_examples=100, deadline=None)
@given(case=_case())
def test_check_rejects_iff_a_side_exceeds_the_limit(case: tuple[int, int, int]) -> None:
    limit, width, height = case
    with pytest.MonkeyPatch.context() as patch:
        config = _settings_for(patch, limit)
    exceeds = width > limit or height > limit
    try:
        check_image_dimensions(config, width, height)
    except ApiError as exc:
        assert exceeds
        assert exc.status_code == 422
    else:
        assert not exceeds


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with pytest.MonkeyPatch.context() as patch:
        _settings_for(patch, _MAX_DIM)
        patch.setenv("RATE_LIMIT_ANON_PER_MIN", "100000")
        patch.setenv("RATE_LIMIT_USER_PER_MIN", "100000")
        config = load_settings()
        app = create_app(
            config,
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
        )
        yield TestClient(app)


@settings(max_examples=100, deadline=None)
@given(width=_side(_MAX_DIM), height=_side(_MAX_DIM))
def test_capacity_endpoint_returns_422_iff_a_side_exceeds_the_limit(
    client: TestClient, width: int, height: int
) -> None:
    payload = {"payload_type": "image", "width": width, "height": height, "image_mode": "gray8"}
    response = client.post(
        "/capacity", json={"audio_duration_s": 3600, "payload": payload}, headers=_auth()
    )
    if width > _MAX_DIM or height > _MAX_DIM:
        assert response.status_code == 422
        assert response.json()["code"] == "image_dimensions_exceeded"
    else:
        assert response.status_code == 200
