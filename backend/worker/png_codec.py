"""Minimal PNG reader and writer for image Payloads, using only the standard library and NumPy.

The API accepts PNG uploads. The Worker turns one into a ``watermark_core`` ``Image`` in the mode
the caller asked for (``1bit``, ``palette`` or ``gray8``), and writes an extracted ``Image`` back
as a PNG. Non-interlaced files with bit depth 1 to 16 are read. Bad input raises ``InvalidPayload``,
which is a typed, user-safe error. No decompressed size beyond the one the header implies is read.
"""

from __future__ import annotations

import struct
import zlib

import numpy as np
from watermark_core.errors import InvalidPayload
from watermark_core.types import Image, ImageMode

_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_VALID_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_GREY, _RGB, _PALETTE, _GREY_ALPHA, _RGBA = 0, 2, 3, 4, 6
_MAX_PALETTE = 256
_THRESHOLD = 128


def _bad(message: str = "The image is not a valid PNG file.") -> InvalidPayload:
    return InvalidPayload(message)


def _chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if data[:8] != _SIGNATURE:
        raise _bad()
    pos, out = 8, []
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        crc = data[pos + 8 + length : pos + 12 + length]
        if len(body) != length or len(crc) != 4:
            raise _bad()
        if struct.unpack(">I", crc)[0] != zlib.crc32(kind + body):
            raise _bad()
        out.append((kind, body))
        pos += 12 + length
        if kind == b"IEND":
            return out
    raise _bad()


def _paeth(left: int, up: int, corner: int) -> int:
    estimate = left + up - corner
    d_left, d_up, d_corner = abs(estimate - left), abs(estimate - up), abs(estimate - corner)
    if d_left <= d_up and d_left <= d_corner:
        return left
    return up if d_up <= d_corner else corner


def _unfilter(raw: bytes, height: int, stride: int, bpp: int) -> list[bytearray]:
    rows: list[bytearray] = []
    zero = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1 : start + 1 + stride])
        prev = rows[-1] if rows else zero
        if kind == 0:
            pass
        elif kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                corner = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, prev[i], corner)) & 255
        else:
            raise _bad()
        rows.append(line)
    return rows


def _samples(rows: list[bytearray], width: int, channels: int, depth: int) -> np.ndarray:
    """Return an array ``(height, width, channels)`` of samples at their native depth."""
    block = np.frombuffer(b"".join(bytes(r) for r in rows), dtype=np.uint8).reshape(len(rows), -1)
    if depth == 16:
        block = block.reshape(len(rows), -1, 2)[:, :, 0]  # keep the high byte
    elif depth < 8:
        block = np.unpackbits(block, axis=1).reshape((len(rows), -1, depth))
        weights = 1 << np.arange(depth - 1, -1, -1, dtype=np.uint8)
        block = (block * weights).sum(axis=2, dtype=np.uint8)
    return block[:, : width * channels].reshape(len(rows), width, channels)


def _to_gray8(values: np.ndarray, colour_type: int, depth: int, palette: np.ndarray) -> np.ndarray:
    if colour_type == _PALETTE:
        table = palette.astype(np.int64)
        luma = (299 * table[:, 0] + 587 * table[:, 1] + 114 * table[:, 2]) // 1000
        return luma.astype(np.uint8)[values[:, :, 0]]
    if colour_type in (_RGB, _RGBA):
        v = values.astype(np.int64)
        return ((299 * v[:, :, 0] + 587 * v[:, :, 1] + 114 * v[:, :, 2]) // 1000).astype(np.uint8)
    grey = values[:, :, 0].astype(np.int64)
    if depth < 8:
        grey = grey * 255 // ((1 << depth) - 1)
    return grey.astype(np.uint8)


def _rows(chunks: list[tuple[bytes, bytes]]) -> tuple[np.ndarray, int, int]:
    """Parse the header and pixel data. Returns samples, colour type and bit depth."""
    if not chunks or chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13:
        raise _bad()
    width, height, depth, colour_type, _comp, _filt, interlace = struct.unpack(
        ">IIBBBBB", chunks[0][1]
    )
    if width <= 0 or height <= 0 or colour_type not in _CHANNELS:
        raise _bad()
    if depth not in _VALID_DEPTHS[colour_type] or interlace != 0:
        raise _bad("This PNG variant is not supported. Use a non-interlaced PNG.")
    channels = _CHANNELS[colour_type]
    stride = -(-width * channels * depth // 8)
    expected = height * (stride + 1)
    decomp = zlib.decompressobj()
    try:
        raw = decomp.decompress(b"".join(b for k, b in chunks if k == b"IDAT"), expected + 1)
        raw += decomp.flush()
    except zlib.error:
        raise _bad() from None
    if len(raw) != expected:
        raise _bad()
    rows = _unfilter(raw, height, stride, max(1, channels * depth // 8))
    return _samples(rows, width, channels, depth), colour_type, depth


def decode_png(data: bytes, mode: ImageMode) -> Image:
    """Decode a PNG into an ``Image`` of ``mode``. Raises ``InvalidPayload`` for bad input."""
    chunks = _chunks(data)
    values, colour_type, depth = _rows(chunks)
    height, width = int(values.shape[0]), int(values.shape[1])
    plte = next((b for k, b in chunks if k == b"PLTE"), b"")
    colours = np.frombuffer(plte[: len(plte) // 3 * 3], dtype=np.uint8).reshape(-1, 3)
    if colour_type == _PALETTE and (colours.shape[0] == 0 or int(values.max()) >= colours.shape[0]):
        raise _bad()
    if mode is ImageMode.PALETTE:
        if colour_type != _PALETTE or colours.shape[0] > _MAX_PALETTE:
            raise InvalidPayload("Palette mode needs a PNG with a palette of up to 256 colours.")
        palette = tuple((int(r), int(g), int(b)) for r, g, b in colours)
        return Image(width, height, mode, values[:, :, 0].tobytes(), palette)
    grey = _to_gray8(values, colour_type, depth, colours)
    if mode is ImageMode.BINARY:
        return Image(width, height, mode, (grey >= _THRESHOLD).astype(np.uint8).tobytes())
    return Image(width, height, ImageMode.GRAY8, grey.tobytes())


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def encode_png(image: Image) -> bytes:
    """Write an ``Image`` as a PNG: 8-bit grey (0 or 255 for 1bit) or 8-bit palette."""
    pixels = np.frombuffer(image.pixels, dtype=np.uint8).reshape(image.height, image.width)
    if image.mode is ImageMode.PALETTE:
        colour_type = _PALETTE
        extra = _chunk(b"PLTE", bytes(v for colour in image.palette for v in colour))
    else:
        colour_type = _GREY
        extra = b""
        if image.mode is ImageMode.BINARY:
            pixels = pixels * 255
    filtered = np.concatenate([np.zeros((image.height, 1), np.uint8), pixels], axis=1)
    header = struct.pack(">IIBBBBB", image.width, image.height, 8, colour_type, 0, 0, 0)
    return (
        _SIGNATURE
        + _chunk(b"IHDR", header)
        + extra
        + _chunk(b"IDAT", zlib.compress(filtered.tobytes(), 9))
        + _chunk(b"IEND", b"")
    )
