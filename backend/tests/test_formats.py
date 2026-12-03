"""Unit tests for the format registry and the WAV handler (Requirements 9.2 to 9.4, 9.8, 6.6)."""

from __future__ import annotations

import io
import wave

import numpy as np
import pytest
from watermark_core import (
    AudioBuffer,
    AudioFormatHandler,
    DecodeFailed,
    FormatRegistry,
    SourceParams,
    UnsupportedFormat,
    WavHandler,
    default_registry,
)

_BITS = {"PCM_8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "FLOAT": 32}


def _buffer(subtype: str, channels: int, rate: int = 22050) -> AudioBuffer:
    rng = np.random.default_rng(1)
    samples = rng.uniform(-0.9, 0.9, size=(channels, 500))
    source = SourceParams(bit_depth=_BITS[subtype], subtype=subtype)
    return AudioBuffer(samples=samples, sample_rate=rate, source=source)


@pytest.mark.parametrize("subtype", list(_BITS))
@pytest.mark.parametrize("channels", [1, 2, 3])
def test_wav_round_trip_preserves_parameters(subtype: str, channels: int) -> None:
    handler = WavHandler()
    original = _buffer(subtype, channels)
    first = handler.encode(original)
    decoded = handler.decode(first)
    assert decoded.sample_rate == original.sample_rate
    assert decoded.channels == channels
    assert decoded.source == SourceParams(bit_depth=_BITS[subtype], subtype=subtype)
    # Re-encoding decoded audio is lossless.
    assert handler.encode(decoded) == first
    tolerance = 1.0 / 2 ** (_BITS[subtype] - 1) if subtype != "FLOAT" else 1e-6
    assert np.max(np.abs(decoded.samples - original.samples)) <= tolerance


def test_wav_output_is_readable_by_stdlib() -> None:
    data = WavHandler().encode(_buffer("PCM_16", 2, rate=44100))
    with wave.open(io.BytesIO(data)) as reader:
        params = (reader.getnchannels(), reader.getsampwidth(), reader.getframerate())
        assert params == (2, 2, 44100)
        assert reader.getnframes() == 500


def test_stdlib_written_wav_decodes() -> None:
    stream = io.BytesIO()
    with wave.open(stream, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(1)
        writer.setframerate(8000)
        writer.writeframes(bytes([128, 255, 0]))
    decoded = WavHandler().decode(stream.getvalue())
    assert decoded.source.subtype == "PCM_8"
    assert decoded.samples[0].tolist() == [0.0, 127 / 128, -1.0]


def test_detection_uses_content_not_name() -> None:
    registry = default_registry()
    data = WavHandler().encode(_buffer("PCM_16", 1))
    assert registry.detect(data).name == "wav"
    with pytest.raises(UnsupportedFormat):
        registry.detect(b"ID3\x03\x00" + b"\x00" * 100)


def test_truncated_and_unsupported_files() -> None:
    handler = WavHandler()
    with pytest.raises(DecodeFailed):
        handler.decode(b"RIFF\x04\x00\x00\x00WAVE")
    with pytest.raises(UnsupportedFormat):
        handler.decode(b"not a wav file at all")


def test_supported_listing_and_lossy_flag_and_dummy_handler() -> None:
    class Dummy(AudioFormatHandler):
        name = "dummy"
        extensions = (".dmy",)
        mime_types = ("audio/x-dummy",)
        lossy = True

        def detect(self, head: bytes) -> bool:
            return head.startswith(b"DUMMY")

        def decode(self, data: bytes) -> AudioBuffer:
            raise DecodeFailed

        def encode(self, buffer: AudioBuffer) -> bytes:
            return b"DUMMY"

    registry = FormatRegistry()
    registry.register(WavHandler())
    registry.register(Dummy())
    assert [(f.name, f.lossy) for f in registry.supported()] == [("wav", False), ("dummy", True)]
    assert registry.detect(b"DUMMY123").name == "dummy"
    with pytest.raises(ValueError, match="already registered"):
        registry.register(Dummy())
