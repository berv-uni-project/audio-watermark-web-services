"""Audio container handling: the handler interface, the registry, and the WAV handler.

The Embedder and Extractor only see ``AudioBuffer`` objects. Adding a format means writing an
``AudioFormatHandler`` and registering it; nothing else changes (Requirements 9.1, 9.2, 9.7).
Only numpy and the standard library are used.
"""

from __future__ import annotations

import struct
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

from .errors import DecodeFailed, UnsupportedFormat
from .types import AudioBuffer, SourceParams

_FORMAT_PCM = 0x0001
_FORMAT_FLOAT = 0x0003
_FORMAT_EXTENSIBLE = 0xFFFE
_MAX_RIFF_SIZE = 2**32 - 1
_MAX_CHANNELS = 0xFFFF

# subtype name -> (bits per sample, is float)
_SUBTYPES: dict[str, tuple[int, bool]] = {
    "PCM_8": (8, False),
    "PCM_16": (16, False),
    "PCM_24": (24, False),
    "PCM_32": (32, False),
    "FLOAT": (32, True),
}
_SUBTYPE_BY_LAYOUT = {layout: name for name, layout in _SUBTYPES.items()}

_PCM_GUID_TAIL = b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"


@dataclass(frozen=True)
class FormatInfo:
    """Public description of a registered format, for the supported-formats listing."""

    name: str
    extensions: tuple[str, ...]
    mime_types: tuple[str, ...]
    lossy: bool


class AudioFormatHandler(ABC):
    """Interface every audio container handler implements (Requirement 9.2)."""

    name: str
    extensions: tuple[str, ...]
    mime_types: tuple[str, ...]
    lossy: bool = False
    #: Number of leading bytes ``detect`` needs.
    head_size: int = 64

    @abstractmethod
    def detect(self, head: bytes) -> bool:
        """Return True when the leading bytes of a file belong to this format."""

    @abstractmethod
    def decode(self, data: bytes) -> AudioBuffer:
        """Decode a whole file to PCM. Raises ``DecodeFailed`` or ``UnsupportedFormat``."""

    @abstractmethod
    def encode(self, buffer: AudioBuffer) -> bytes:
        """Encode PCM using the parameters stored in ``buffer.source``."""

    def info(self) -> FormatInfo:
        """Describe this handler."""
        return FormatInfo(self.name, self.extensions, self.mime_types, self.lossy)


class FormatRegistry:
    """Holds handlers and finds the right one from file content (Requirement 9.3)."""

    def __init__(self) -> None:
        self._handlers: list[AudioFormatHandler] = []

    def register(self, handler: AudioFormatHandler) -> None:
        """Add a handler. Names must be unique."""
        if any(existing.name == handler.name for existing in self._handlers):
            raise ValueError(f"a handler named {handler.name!r} is already registered")
        self._handlers.append(handler)

    def detect(self, data: bytes) -> AudioFormatHandler:
        """Return the handler matching the content. Raises ``UnsupportedFormat`` otherwise.

        The file name or extension is never consulted.
        """
        for handler in self._handlers:
            if handler.detect(data[: handler.head_size]):
                return handler
        raise UnsupportedFormat(
            "The audio format is not supported. Supported formats: "
            + (", ".join(info.name for info in self.supported()) or "none")
            + "."
        )

    def decode(self, data: bytes) -> tuple[AudioFormatHandler, AudioBuffer]:
        """Detect the format and decode the file."""
        handler = self.detect(data)
        return handler, handler.decode(data)

    def supported(self) -> list[FormatInfo]:
        """List the registered formats."""
        return [handler.info() for handler in self._handlers]


class WavHandler(AudioFormatHandler):
    """RIFF/WAVE with 8, 16, 24, 32-bit integer PCM and 32-bit float samples."""

    name = "wav"
    extensions = (".wav",)
    mime_types = ("audio/wav", "audio/x-wav", "audio/wave")
    lossy = False
    head_size = 12

    def detect(self, head: bytes) -> bool:
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"

    def decode(self, data: bytes) -> AudioBuffer:
        if not self.detect(data[:12]):
            raise UnsupportedFormat("The file is not a WAV file.")
        fmt, payload = _read_chunks(data)
        tag, channels, rate, bits, block_align = fmt
        subtype = _SUBTYPE_BY_LAYOUT.get((bits, tag == _FORMAT_FLOAT))
        if subtype is None:
            raise UnsupportedFormat(
                "Only 8, 16, 24 and 32-bit PCM and 32-bit float WAV files are supported."
            )
        sample_bytes = bits // 8
        if channels < 1 or rate < 1 or block_align != channels * sample_bytes:
            raise DecodeFailed("The WAV header is inconsistent.")
        frames = len(payload) // block_align
        raw = payload[: frames * block_align]
        samples = _unpack(raw, subtype).reshape(frames, channels).T
        return AudioBuffer(
            samples=np.ascontiguousarray(samples),
            sample_rate=rate,
            source=SourceParams(bit_depth=bits, subtype=subtype, lossy=False),
        )

    def encode(self, buffer: AudioBuffer) -> bytes:
        layout = _SUBTYPES.get(buffer.source.subtype)
        if layout is None:
            raise UnsupportedFormat(f"Cannot write WAV with subtype {buffer.source.subtype!r}.")
        bits, is_float = layout
        channels = buffer.channels
        if not 1 <= channels <= _MAX_CHANNELS:
            raise UnsupportedFormat("The channel count cannot be stored in a WAV file.")
        body = _pack(buffer.samples.T, buffer.source.subtype)
        block_align = channels * bits // 8
        tag = _FORMAT_FLOAT if is_float else _FORMAT_PCM
        fmt_fields = struct.pack(
            "<HHIIHH",
            tag,
            channels,
            buffer.sample_rate,
            buffer.sample_rate * block_align,
            block_align,
            bits,
        )
        if channels > 2 or bits > 16:
            tag_guid = struct.pack("<H", tag) + _PCM_GUID_TAIL
            fmt_fields = (
                struct.pack(
                    "<HHIIHH",
                    _FORMAT_EXTENSIBLE,
                    channels,
                    buffer.sample_rate,
                    buffer.sample_rate * block_align,
                    block_align,
                    bits,
                )
                + struct.pack("<HHI", 22, bits, 0)
                + tag_guid
            )
        pad = b"\x00" if len(body) % 2 else b""
        riff_size = 4 + 8 + len(fmt_fields) + 8 + len(body) + len(pad)
        if riff_size > _MAX_RIFF_SIZE:
            raise UnsupportedFormat("The audio is too large for a WAV file.")
        return b"".join(
            (
                b"RIFF",
                struct.pack("<I", riff_size),
                b"WAVE",
                b"fmt ",
                struct.pack("<I", len(fmt_fields)),
                fmt_fields,
                b"data",
                struct.pack("<I", len(body)),
                body,
                pad,
            )
        )


def _read_chunks(data: bytes) -> tuple[tuple[int, int, int, int, int], bytes]:
    """Walk the RIFF chunks and return the format fields and the data chunk bytes."""
    fmt: tuple[int, int, int, int, int] | None = None
    pos = 12
    end = len(data)
    while pos + 8 <= end:
        chunk_id = data[pos : pos + 4]
        (size,) = struct.unpack_from("<I", data, pos + 4)
        start = pos + 8
        if chunk_id == b"fmt ":
            fmt = _parse_fmt(data[start : start + size])
        elif chunk_id == b"data":
            if fmt is None:
                raise DecodeFailed("The WAV data chunk comes before the format chunk.")
            # A streamed or truncated file may declare more bytes than exist.
            return fmt, data[start : min(start + size, end)]
        pos = start + size + (size & 1)
    raise DecodeFailed("The WAV file has no audio data.")


def _parse_fmt(chunk: bytes) -> tuple[int, int, int, int, int]:
    if len(chunk) < 16:
        raise DecodeFailed("The WAV format chunk is too short.")
    tag, channels, rate, _byte_rate, block_align, bits = struct.unpack_from("<HHIIHH", chunk)
    if tag == _FORMAT_EXTENSIBLE:
        if len(chunk) < 26:
            raise DecodeFailed("The WAV format chunk is too short.")
        (tag,) = struct.unpack_from("<H", chunk, 24)
    if tag not in (_FORMAT_PCM, _FORMAT_FLOAT):
        raise UnsupportedFormat("Only PCM and float WAV files are supported.")
    return tag, channels, rate, bits, block_align


def _unpack(raw: bytes, subtype: str) -> np.ndarray:
    """Convert interleaved little-endian bytes to a flat float64 array in [-1, 1]."""
    if subtype == "PCM_8":
        return (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    if subtype == "PCM_16":
        return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    if subtype == "PCM_24":
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        value = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        value = np.where(value & 0x800000, value - 0x1000000, value)
        return value.astype(np.float64) / 8388608.0
    if subtype == "PCM_32":
        return np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    return np.frombuffer(raw, dtype="<f4").astype(np.float64)


def _pack(frames_first: np.ndarray, subtype: str) -> bytes:
    """Convert float64 samples shaped (frames, channels) to interleaved little-endian bytes."""
    flat = np.ascontiguousarray(frames_first, dtype=np.float64).reshape(-1)
    if subtype == "FLOAT":
        return flat.astype("<f4").tobytes()
    bits = _SUBTYPES[subtype][0]
    scale = float(2 ** (bits - 1))
    quantised = np.clip(np.rint(flat * scale), -scale, scale - 1).astype(np.int64)
    if bits == 8:
        return (quantised + 128).astype(np.uint8).tobytes()
    if bits == 16:
        return quantised.astype("<i2").tobytes()
    if bits == 24:
        as32 = quantised.astype("<i4").view(np.uint8).reshape(-1, 4)
        return as32[:, :3].tobytes()
    return quantised.astype("<i4").tobytes()


def default_registry() -> FormatRegistry:
    """Return a registry holding the built-in handlers (WAV)."""
    registry = FormatRegistry()
    registry.register(WavHandler())
    return registry
