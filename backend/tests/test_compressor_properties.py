"""Property test for the payload compressor.

Feature: watermark-platform-modernisation, Property 21: Payload compressor round trip
"""

from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core.compressor import compress, decompress
from watermark_core.types import Image, ImageMode

_DIM = st.integers(min_value=1, max_value=48)
_COLOUR = st.tuples(*[st.integers(0, 255)] * 3)


@st.composite
def _images(draw: st.DrawFn) -> Image:
    """Draw a 1-bit, palette (1 to 256 colours), or 8-bit greyscale image."""
    mode = draw(st.sampled_from(list(ImageMode)))
    width, height = draw(_DIM), draw(_DIM)
    count = width * height
    if mode is ImageMode.BINARY:
        pixels = draw(
            st.binary(min_size=count, max_size=count).map(lambda b: bytes(v & 1 for v in b))
        )
        return Image(width, height, mode, pixels)
    if mode is ImageMode.PALETTE:
        palette = tuple(draw(st.lists(_COLOUR, min_size=1, max_size=256)))
        indices = st.integers(0, len(palette) - 1)
        pixels = bytes(draw(st.lists(indices, min_size=count, max_size=count)))
        return Image(width, height, mode, pixels, palette)
    return Image(width, height, mode, draw(st.binary(min_size=count, max_size=count)))


# **Validates: Requirements 16.9, 16.10**
@settings(max_examples=100, deadline=None)
@given(image=_images())
def test_compressor_round_trip(image: Image) -> None:
    assert decompress(compress(image, image.mode)) == image
