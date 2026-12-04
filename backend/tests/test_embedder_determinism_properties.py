"""Property test for Embedder determinism.

Feature: watermark-platform-modernisation, Property 3: Embedding is deterministic
"""

from __future__ import annotations

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core import AudioBuffer, SourceParams, SpreadSpectrumEmbedder, derive
from watermark_core.profiles import load_profiles

_SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
_PROFILES = list(load_profiles().values())
_KEYS = st.text(min_size=8, max_size=64)
_RATES = st.sampled_from([16000, 22050, 44100])
_DURATION_S = 3.0


@st.composite
def _audio_buffers(draw: st.DrawFn) -> AudioBuffer:
    """Draw a mono or stereo buffer of seeded noise at a common sample rate."""
    rate = draw(_RATES)
    channels = draw(st.integers(1, 2))
    seed = draw(st.integers(0, 2**32 - 1))
    level = draw(st.floats(0.001, 0.5))
    rng = np.random.default_rng(seed)
    samples = rng.normal(0.0, level, (channels, int(_DURATION_S * rate)))
    return AudioBuffer(np.clip(samples, -1.0, 1.0), rate, _SOURCE)


_BITS = st.lists(st.integers(0, 1), min_size=1, max_size=96).map(
    lambda values: np.array(values, dtype=np.uint8)
)


# **Validates: Requirements 6.15**
@settings(max_examples=100, deadline=None)
@given(audio=_audio_buffers(), bits=_BITS, key=_KEYS, profile=st.sampled_from(_PROFILES))
def test_embedding_is_deterministic(
    audio: AudioBuffer, bits: np.ndarray, key: str, profile: object
) -> None:
    keys = derive(key)
    embedder = SpreadSpectrumEmbedder()
    first = embedder.embed(audio, bits, keys, profile)  # type: ignore[arg-type]
    second = embedder.embed(audio, bits, derive(key), profile)  # type: ignore[arg-type]
    assert first.samples.tobytes() == second.samples.tobytes()
    assert first.sample_rate == second.sample_rate
    assert first.source == second.source
