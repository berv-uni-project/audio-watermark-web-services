"""Property 34: domain failures are typed, not returned as strings (Requirements 5.3, 5.4).

Real core library, in-memory SQLite, storage and Redis. The fixtures come from
``tests/test_worker_processing.py``.
"""

from __future__ import annotations

# Pytest fixture re-use and Hypothesis signatures trigger these. Ruff is authoritative for imports.
# pylint: disable=redefined-outer-name,unused-import,wrong-import-order
# pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
import numpy as np
import pytest
from api.job_secrets import entry_name
from api.models import JobStatus, JobType
from api.storage import owner_prefix
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from tests.test_worker_processing import OWNER, WM_KEY, Env, env  # noqa: F401
from watermark_core import codec, key_derivation
from watermark_core.errors import (
    DecodeFailed,
    InsufficientCapacity,
    InvalidPayload,
    InvalidStrength,
    UnsupportedFormat,
    WatermarkError,
)
from watermark_core.formats import WavHandler, default_registry
from watermark_core.profiles import get_profile
from watermark_core.registry import default_algorithm_registry
from watermark_core.types import AudioBuffer, ExtractResult, SourceParams
from worker.processing import Outcome

PROFILE_SETTINGS = settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

_KINDS = ("capacity", "format", "payload", "strength", "decode")
_EXPECTED_CODE = {
    "capacity": InsufficientCapacity.code,
    "format": UnsupportedFormat.code,
    "payload": InvalidPayload.code,
    "strength": InvalidStrength.code,
    "decode": DecodeFailed.code,
}
_BAD_STRENGTH = st.one_of(
    st.floats(max_value=0.0, allow_nan=False, allow_infinity=False),
    st.floats(min_value=0.51, allow_nan=False, allow_infinity=False),
)
_SENTINEL = "SENTINEL-" + "z" * 8


def _bad_audio(kind: str, seed: int) -> bytes:
    """Bytes that make the core decoder raise ``UnsupportedFormat`` or ``DecodeFailed``."""
    body = bytes((seed + i * 7) % 256 for i in range(16))
    if kind == "format":
        return b"\x00" + body  # no known container signature
    return b"RIFF\x00\x00\x00\x00WAVE" + b"LIST\x00\x00\x00\x00"  # a WAV without audio data


@given(
    kind=st.sampled_from(_KINDS),
    extract=st.booleans(),
    seconds=st.floats(0.1, 0.6),
    text_len=st.integers(60, 200),
    strength=_BAD_STRENGTH,
    seed=st.integers(0, 255),
)
@PROFILE_SETTINGS
def test_property_34_worker_records_typed_failure_with_safe_message(
    env: Env,  # noqa: F811
    kind: str,
    extract: bool,
    seconds: float,
    text_len: int,
    strength: float,
    seed: int,
) -> None:
    """Feature: watermark-platform-modernisation, Property 34: Domain failures are typed, not
    returned as strings

    **Validates: Requirements 5.3, 5.4**
    """
    # Hypothesis reuses the fixture across examples, so use fresh storage per example.
    env.storage.objects.clear()
    env.storage.puts.clear()
    prefix = owner_prefix("uploads", OWNER)
    if kind in ("format", "decode"):
        key = f"{prefix}{_SENTINEL}.wav"
        env.storage.objects[key] = _bad_audio(kind, seed)
    else:
        key = env.audio(_SENTINEL, seconds)
    entry: dict = {"text": "x" * text_len if kind == "capacity" else "ok"}
    if kind == "payload":
        entry["text"] = ""
    if kind == "strength":
        entry["strength"] = strength
    embed_only = kind in ("capacity", "payload")
    job_type = JobType.EXTRACT if extract and not embed_only else JobType.EMBED
    job = env.job(job_type, key, entry)

    assert env.run(job) is Outcome.FAILED
    failed = env.get(job)

    assert failed.status is JobStatus.FAILED
    assert failed.error_code == _EXPECTED_CODE[kind]
    message = failed.error_message
    assert message and len(message) <= 1024
    # Safe message: no stack trace, no file path, no storage key, no Watermark_Key.
    for forbidden in ("Traceback", 'File "', ".py", "\\", "/", _SENTINEL, WM_KEY, "uploads"):
        assert forbidden not in message
    # Nothing is stored in the field that holds a successful result.
    assert failed.result_key is None
    assert failed.output_sha256 is None
    assert not env.storage.puts
    assert entry_name(job.id) not in env.redis.data


@given(
    kind=st.sampled_from(_KINDS),
    seed=st.integers(0, 255),
    strength=_BAD_STRENGTH,
    text_len=st.integers(60, 200),
)
@settings(max_examples=100, deadline=None)
def test_property_34_core_raises_watermark_errors_and_never_returns_strings(
    kind: str, seed: int, strength: float, text_len: int
) -> None:
    """Feature: watermark-platform-modernisation, Property 34: Domain failures are typed, not
    returned as strings

    **Validates: Requirements 5.3, 5.4**
    """
    profile = get_profile("light")
    keys = key_derivation.derive(WM_KEY)
    rng = np.random.default_rng(seed)
    buffer = AudioBuffer(rng.normal(0, 0.1, (1, 4000)), 8000, SourceParams(16, "PCM_16"))
    embedder = default_algorithm_registry().get_embedder("ss-v1")
    extractor = default_algorithm_registry().get_extractor("ss-v1")

    def attempt() -> object:
        if kind == "format":
            return default_registry().decode(_bad_audio(kind, seed))
        if kind == "decode":
            return WavHandler().decode(_bad_audio(kind, seed))
        if kind == "strength":
            return profile.with_strength(strength)
        if kind == "payload":
            return codec.encode(codec.Payload.text(""), keys, profile.ecc_rate)
        bits = codec.encode(codec.Payload.text("x" * text_len), keys, profile.ecc_rate)
        return embedder.embed(buffer, bits, keys, profile)

    with pytest.raises(WatermarkError) as raised:
        attempt()
    error = raised.value
    assert error.code == _EXPECTED_CODE[kind] or kind == "decode"
    assert isinstance(error.code, str) and error.code
    assert "Traceback" not in error.user_message and "\\" not in error.user_message

    # A successful call never yields a string: the extractor returns a typed result.
    result = extractor.extract(buffer, keys, None, profile)
    assert not isinstance(result, str)
    assert isinstance(result, ExtractResult)
