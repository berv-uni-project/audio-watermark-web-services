"""Property test for format detection (Requirement 9.3)."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core.errors import UnsupportedFormat
from watermark_core.formats import WavHandler, default_registry
from watermark_core.types import AudioBuffer, SourceParams

_SUBTYPE_BITS = {"PCM_8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "FLOAT": 32}

_file_names = st.one_of(
    st.sampled_from(["a.wav", "a.mp3", "a.flac", "a.ogg", "a.txt", "a", "", ".wav", "a.WAV"]),
    st.builds(
        lambda stem, ext: stem + ext,
        st.text(min_size=0, max_size=12),
        st.sampled_from([".wav", ".mp3", ".m4a", ".bin", ".xyz", ""]),
    ),
)


@st.composite
def _wav_files(draw: st.DrawFn) -> bytes:
    subtype = draw(st.sampled_from(sorted(_SUBTYPE_BITS)))
    channels = draw(st.integers(1, 3))
    frames = draw(st.integers(1, 64))
    rate = draw(st.sampled_from([8000, 22050, 44100, 48000]))
    samples = draw(
        st.lists(
            st.lists(st.floats(-1.0, 1.0, width=32), min_size=frames, max_size=frames),
            min_size=channels,
            max_size=channels,
        )
    )
    buffer = AudioBuffer(
        samples=np.array(samples, dtype=np.float64),
        sample_rate=rate,
        source=SourceParams(bit_depth=_SUBTYPE_BITS[subtype], subtype=subtype),
    )
    return WavHandler().encode(buffer)


def _is_wav_header(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


# Feature: watermark-platform-modernisation, Property 17: Format detection relies on content, not extension  # noqa: E501
# **Validates: Requirements 9.3**
@settings(max_examples=100, deadline=None)
@given(wav=_wav_files(), name=_file_names)
def test_wav_content_detected_regardless_of_file_name(wav: bytes, name: str) -> None:
    """Valid WAV bytes are detected and decoded whatever the name or extension is."""
    registry = default_registry()
    # The name is deliberately unused: detection has no name input.
    assert name is not None
    handler = registry.detect(wav)
    assert handler.name == "wav"
    used_handler, buffer = registry.decode(wav)
    assert used_handler.name == "wav"
    assert buffer.samples.ndim == 2


# Feature: watermark-platform-modernisation, Property 17: Format detection relies on content, not extension  # noqa: E501
# **Validates: Requirements 9.3**
@settings(max_examples=100, deadline=None)
@given(data=st.binary(max_size=256), name=_file_names)
def test_non_wav_content_rejected_even_with_wav_name(data: bytes, name: str) -> None:
    """Bytes without a RIFF/WAVE header are rejected, even when named ``*.wav``."""
    if _is_wav_header(data):
        data = b"\x00" + data
    assert not _is_wav_header(data)
    assert name is not None
    with pytest.raises(UnsupportedFormat):
        default_registry().detect(data)
    with pytest.raises(UnsupportedFormat):
        default_registry().decode(data)
