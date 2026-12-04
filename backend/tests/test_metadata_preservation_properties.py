"""Property test for audio metadata preservation.

Feature: watermark-platform-modernisation, Property 5: Audio metadata is preserved
"""

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core.capacity import min_duration_for_bits
from watermark_core.codec import Payload, encode
from watermark_core.formats import WavHandler
from watermark_core.key_derivation import derive
from watermark_core.profiles import load_profiles
from watermark_core.ss_v1 import SpreadSpectrumEmbedder
from watermark_core.types import AudioBuffer, SourceParams

_SUBTYPES = {
    "PCM_8": 8,
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "FLOAT": 32,
}
_PROFILES = list(load_profiles().values())
_KEYS = derive("correct horse battery staple")
_WAV = WavHandler()
_EMBEDDER = SpreadSpectrumEmbedder()


# **Validates: Requirements 6.6, 9.4**
@settings(max_examples=100, deadline=None)
@given(
    subtype=st.sampled_from(sorted(_SUBTYPES)),
    sample_rate=st.sampled_from([8000, 16000, 22050, 32000, 44100, 48000, 96000]),
    channels=st.integers(1, 3),
    profile=st.sampled_from(_PROFILES),
    reference_id=st.integers(0, 2**64 - 1),
    seed=st.integers(0, 2**32 - 1),
)
def test_embedding_preserves_audio_metadata(
    subtype: str,
    sample_rate: int,
    channels: int,
    profile,
    reference_id: int,
    seed: int,
) -> None:
    bits = encode(Payload.reference(reference_id), _KEYS, profile.ecc_rate)
    seconds = min_duration_for_bits(bits.size, profile, sample_rate) * 1.5 + 3.0
    rng = np.random.default_rng(seed)
    samples = rng.uniform(-0.3, 0.3, (channels, int(seconds * sample_rate)))
    source = SourceParams(bit_depth=_SUBTYPES[subtype], subtype=subtype)
    original = _WAV.decode(_WAV.encode(AudioBuffer(samples, sample_rate, source)))

    marked = _EMBEDDER.embed(original, bits, _KEYS, profile)
    result = _WAV.decode(_WAV.encode(marked))

    assert result.sample_rate == original.sample_rate == sample_rate
    assert result.channels == original.channels == channels
    assert result.source.bit_depth == original.source.bit_depth == _SUBTYPES[subtype]
    assert result.source.subtype == subtype
    assert result.frames == original.frames
