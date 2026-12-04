"""Property test for repeated copies.

Feature: watermark-platform-modernisation, Property 13: Repeated copies improve or preserve recovery
"""

from __future__ import annotations

import numpy as np
from _hypothesis import examples
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core import (
    AudioBuffer,
    ExtractStatus,
    Payload,
    RobustnessProfile,
    SourceParams,
    SpreadSpectrumEmbedder,
    SpreadSpectrumExtractor,
    derive,
    encode,
)
from watermark_core.ss_v1 import PREAMBLE_BITS, make_layout

RATE = 8000
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
# A non-default profile is not SNR-clamped. Short spreading keeps the examples fast.
PROFILE = RobustnessProfile(
    name="repeated-copies-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
)
_MAX_COPIES = 6


def _recovered(audio: AudioBuffer, keys) -> bool:
    result = SpreadSpectrumExtractor().extract(audio, keys, None, PROFILE)
    return result.status is ExtractStatus.VERIFIED


# **Validates: Requirements 8.9**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(), deadline=None)
@given(
    key=st.text(min_size=8, max_size=32),
    reference=st.integers(0, 2**64 - 1),
    seed=st.integers(0, 2**16),
    noise_ratio=st.floats(0.0, 1.0),
    few=st.integers(2, 4),
)
def test_more_copies_never_lose_a_recovered_payload(
    key: str, reference: int, seed: int, noise_ratio: float, few: int
) -> None:
    keys = derive(key)
    bits = encode(Payload.reference(reference), keys, PROFILE.ecc_rate)
    copy_slots = PREAMBLE_BITS + bits.size

    # Size the audio to hold exactly _MAX_COPIES whole copies, with a little spare slack.
    layout = make_layout(RATE, RATE, PROFILE.spreading_factor)
    slots_per_frame = layout.coeffs_per_frame / PROFILE.spreading_factor
    frames = int(np.ceil((_MAX_COPIES * copy_slots + 1) / slots_per_frame))
    rng = np.random.default_rng(seed)
    host = rng.normal(0.0, 0.1, (1, frames * layout.frame_len))
    original = AudioBuffer(host, RATE, SOURCE)
    marked = SpreadSpectrumEmbedder().embed(original, bits, keys, PROFILE)

    noisy_samples = marked.samples + rng.normal(0.0, 0.1 * noise_ratio, marked.samples.shape)
    noisy = AudioBuffer(np.clip(noisy_samples, -1.0, 1.0), RATE, SOURCE)

    # The same noisy signal cut to fewer whole copies: its samples are a prefix of the long one.
    few_frames = int(np.ceil(few * copy_slots / slots_per_frame))
    fewer = AudioBuffer(noisy.samples[:, : few_frames * layout.frame_len], RATE, SOURCE)

    if _recovered(fewer, keys):
        assert _recovered(noisy, keys)
