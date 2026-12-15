"""Property test for capacity arithmetic across the estimate endpoint and the fit check
(Requirements 16.3, 16.4, 16.7).

Job creation (task 7.14) is not built yet. It will call ``capacity.ensure_fits``, which maps to
HTTP 422 ``insufficient_capacity``, so this test uses that function as the Job-creation check.
"""

from __future__ import annotations

import io
import math

import pytest
from api.app import create_app
from api.settings import load_settings
from api.storage import Storage
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok
from watermark_core import capacity
from watermark_core.errors import InsufficientCapacity
from watermark_core.profiles import get_profile
from watermark_core.types import ImageMode, PayloadType

_CREDS = {"access_key_id": "AKIATESTKEY", "secret_access_key": "secret"}  # noqa: S106
_PROFILES = ["light", "standard", "robust"]


@pytest.fixture(scope="module")
def client():
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {
            **ENV,
            "RATE_LIMIT_ANON_PER_MIN": "100000",
            "RATE_LIMIT_USER_PER_MIN": "100000",
        }.items():
            patch.setenv(name, value)
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            storage=Storage("bucket", public_endpoint="https://pub.invalid:4566", **_CREDS),
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
        )
        yield TestClient(app)


_payloads = st.one_of(
    st.just({"payload_type": "reference"}),
    st.integers(min_value=1, max_value=256).map(
        lambda n: {"payload_type": "text", "byte_length": n}
    ),
    st.builds(
        lambda w, h, mode: {
            "payload_type": "image",
            "width": w,
            "height": h,
            "image_mode": mode,
        },
        st.integers(min_value=1, max_value=64),
        st.integers(min_value=1, max_value=64),
        st.sampled_from(["1bit", "gray8"]),
    ),
)
_durations = st.one_of(
    st.floats(min_value=0, max_value=3600, allow_nan=False, allow_infinity=False),
    st.integers(min_value=0, max_value=600).map(float),
)
_sample_rates = st.one_of(st.none(), st.sampled_from([8000, 22050, 44100, 48000]))


def _description(payload: dict) -> capacity.PayloadDescription:
    kind = PayloadType(payload["payload_type"])
    if kind is PayloadType.IMAGE:
        return capacity.PayloadDescription(
            kind,
            width=payload["width"],
            height=payload["height"],
            image_mode=ImageMode(payload["image_mode"]),
        )
    return capacity.PayloadDescription(kind, byte_length=payload.get("byte_length", 0))


# Feature: watermark-platform-modernisation, Property 22: Capacity arithmetic is consistent end to end  # noqa: E501
# **Validates: Requirements 16.3, 16.4, 16.7**
@settings(max_examples=100, deadline=None)
@given(
    duration=_durations,
    profile_name=st.sampled_from(_PROFILES),
    payload=_payloads,
    sample_rate=_sample_rates,
)
def test_capacity_arithmetic_is_consistent_end_to_end(
    client,
    duration,
    profile_name,
    payload,
    sample_rate,  # noqa: ANN001
) -> None:
    profile = get_profile(profile_name)
    description = _description(payload)
    body = {"profile": profile_name, "audio_duration_s": duration, "payload": payload}
    if sample_rate is not None:
        body["sample_rate"] = sample_rate
    response = client.post("/capacity", json=body, headers=_auth())
    assert response.status_code == 200
    estimate = response.json()

    # Capacity is floor(duration * net_bit_rate) - overhead, limited by the slot count when the
    # sample rate is known. Required bits come from the Payload description alone.
    rate_based = max(
        0, math.floor(duration * profile.net_bit_rate) - capacity.CAPACITY_OVERHEAD_BITS
    )
    if sample_rate is None:
        assert estimate["capacity_bits"] == rate_based
    else:
        assert estimate["capacity_bits"] <= rate_based
    assert estimate["required_bits"] == capacity.required_bits(description, profile)
    assert estimate["fits"] == (estimate["required_bits"] <= estimate["capacity_bits"])

    # The minimum duration and the provided duration agree with those same numbers.
    minimum = estimate["min_duration_s"]
    assert capacity.capacity_bits(minimum, profile, sample_rate) >= estimate["required_bits"]
    if estimate["fits"]:
        assert minimum <= duration
    else:
        assert minimum > duration

    # The Job-creation check rejects if and only if required_bits > capacity_bits.
    try:
        checked = capacity.ensure_fits(duration, description, profile, sample_rate)
    except InsufficientCapacity as exc:
        assert not estimate["fits"]
        assert exc.code == "insufficient_capacity"
        assert exc.capacity_bits == estimate["capacity_bits"]
        assert exc.required_bits == estimate["required_bits"]
        assert exc.min_duration_s == minimum
        assert exc.required_bits > exc.capacity_bits
    else:
        assert estimate["fits"]
        assert checked.capacity_bits == estimate["capacity_bits"]
        assert checked.required_bits == estimate["required_bits"]
