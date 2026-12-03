"""Property test for the watermark codec.

Feature: watermark-platform-modernisation, Property 1: Watermark codec round trip
"""

from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core.codec import Payload, decode, encode
from watermark_core.key_derivation import derive
from watermark_core.profiles import load_profiles
from watermark_core.types import Image, ImageMode

_ECC_RATES = [profile.ecc_rate for profile in load_profiles().values()]
_KEYS = st.text(min_size=8, max_size=64)
_DIM = st.integers(min_value=1, max_value=24)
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


_TEXTS = st.text(min_size=1, max_size=256).filter(lambda s: 1 <= len(s.encode("utf-8")) <= 256)

_PAYLOADS = st.one_of(
    _TEXTS.map(Payload.text),
    st.integers(0, 2**64 - 1).map(Payload.reference),
    _images().map(Payload.image),
)


# **Validates: Requirements 6.14**
@settings(max_examples=100, deadline=None)
@given(payload=_PAYLOADS, key=_KEYS, ecc_rate=st.sampled_from(_ECC_RATES))
def test_codec_round_trip(payload: Payload, key: str, ecc_rate: float) -> None:
    keys = derive(key)
    decoded = decode(encode(payload, keys, ecc_rate), keys, ecc_rate)
    assert decoded == payload
    assert decoded.verified
