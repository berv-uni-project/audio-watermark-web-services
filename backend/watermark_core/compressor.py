"""Lossless image packing for the Payload (Requirements 16.9, 16.10).

Wire format (all integers big-endian)::

    mode: u8 | width: u32 | height: u32 | body

* ``BINARY``: ``body`` is the pixels packed 8 per byte, most significant bit first. Each pixel
  must be 0 or 1.
* ``PALETTE``: ``body`` is ``n - 1: u8``, ``n`` RGB triples, then the zlib-compressed indices.
* ``GRAY8``: ``body`` is the zlib-compressed rows after a per-row "Sub" filter (each byte minus
  its left neighbour, modulo 256).
"""

from __future__ import annotations

import struct
import zlib

import numpy as np

from .errors import InvalidPayload
from .types import Image, ImageMode

_HEADER = struct.Struct(">BII")
_MODE_CODES: dict[ImageMode, int] = {
    ImageMode.BINARY: 1,
    ImageMode.PALETTE: 2,
    ImageMode.GRAY8: 3,
}
_CODE_MODES = {code: mode for mode, code in _MODE_CODES.items()}
_MAX_PALETTE = 256
_ZLIB_LEVEL = 9


def _inflate(data: bytes, expected: int) -> bytes:
    """Inflate ``data`` and require exactly ``expected`` bytes (bounded against zlib bombs)."""
    decomp = zlib.decompressobj()
    try:
        out = decomp.decompress(data, expected + 1)
        out += decomp.flush()
    except zlib.error as exc:
        raise InvalidPayload("The compressed image data is corrupt.") from exc
    if len(out) != expected or not decomp.eof or decomp.unused_data:
        raise InvalidPayload("The compressed image data has an unexpected size.")
    return out


class PayloadCompressor:
    """Lossless compressor for 1-bit, palette (up to 256 colours), and 8-bit greyscale images."""

    @staticmethod
    def compress(image: Image, mode: ImageMode) -> bytes:
        """Pack ``image`` into bytes. ``mode`` must equal ``image.mode``."""
        if mode not in _MODE_CODES or image.mode != mode:
            raise InvalidPayload("The image mode is not supported or does not match.")
        header = _HEADER.pack(_MODE_CODES[mode], image.width, image.height)
        pixels = np.frombuffer(image.pixels, dtype=np.uint8)

        if mode is ImageMode.BINARY:
            if pixels.size and int(pixels.max()) > 1:
                raise InvalidPayload("A 1-bit image may only contain the values 0 and 1.")
            return header + np.packbits(pixels).tobytes()

        if mode is ImageMode.PALETTE:
            palette = image.palette
            if not 1 <= len(palette) <= _MAX_PALETTE:
                raise InvalidPayload("A palette image needs between 1 and 256 colours.")
            if any(len(c) != 3 or any(not 0 <= v <= 255 for v in c) for c in palette):
                raise InvalidPayload("The palette holds an invalid colour.")
            if pixels.size and int(pixels.max()) >= len(palette):
                raise InvalidPayload("A pixel refers to a colour outside the palette.")
            table = bytes([len(palette) - 1]) + bytes(v for colour in palette for v in colour)
            return header + table + zlib.compress(image.pixels, _ZLIB_LEVEL)

        rows = pixels.reshape(image.height, image.width)
        filtered = rows.copy()
        filtered[:, 1:] = rows[:, 1:] - rows[:, :-1]  # uint8 wraps modulo 256
        return header + zlib.compress(filtered.tobytes(), _ZLIB_LEVEL)

    @staticmethod
    def decompress(data: bytes) -> Image:
        """Restore the image packed by :meth:`compress`."""
        if len(data) < _HEADER.size:
            raise InvalidPayload("The compressed image data is truncated.")
        code, width, height = _HEADER.unpack_from(data)
        mode = _CODE_MODES.get(code)
        if mode is None:
            raise InvalidPayload("The compressed image has an unknown mode.")
        if width == 0 or height == 0:
            raise InvalidPayload("The compressed image has invalid dimensions.")
        body = data[_HEADER.size :]
        count = width * height

        if mode is ImageMode.BINARY:
            if len(body) != (count + 7) // 8:
                raise InvalidPayload("The compressed image data has an unexpected size.")
            bits = np.unpackbits(np.frombuffer(body, dtype=np.uint8), count=count)
            return Image(width, height, mode, bits.tobytes())

        if mode is ImageMode.PALETTE:
            if not body:
                raise InvalidPayload("The compressed image data is truncated.")
            n_colours = body[0] + 1
            table_end = 1 + 3 * n_colours
            if len(body) < table_end:
                raise InvalidPayload("The compressed image data is truncated.")
            palette = tuple((body[i], body[i + 1], body[i + 2]) for i in range(1, table_end, 3))
            indices = _inflate(body[table_end:], count)
            if indices and max(indices) >= n_colours:
                raise InvalidPayload("A pixel refers to a colour outside the palette.")
            return Image(width, height, mode, indices, palette)

        raw = _inflate(body, count)
        rows = np.frombuffer(raw, dtype=np.uint8).reshape(height, width)
        restored = np.cumsum(rows, axis=1, dtype=np.uint8)  # inverse of the Sub filter
        return Image(width, height, mode, restored.tobytes())


def compress(image: Image, mode: ImageMode) -> bytes:
    """Pack ``image`` losslessly. See :meth:`PayloadCompressor.compress`."""
    return PayloadCompressor.compress(image, mode)


def decompress(data: bytes) -> Image:
    """Restore an image packed by :func:`compress`."""
    return PayloadCompressor.decompress(data)
