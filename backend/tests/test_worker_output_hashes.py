"""Worker output hashes (Requirement 8.11). Real core library, in-memory SQLite and storage."""

from __future__ import annotations

import numpy as np
import pytest
from api.models import JobStatus, JobType
from api.storage import owner_prefix
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from tests.test_worker_processing import OWNER, Env
from watermark_core.formats import WavHandler
from watermark_core.types import AudioBuffer, SourceParams
from worker.processing import Outcome, sha256_hex

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=6,
)


# Feature: watermark-platform-modernisation, Property 14: Output hash matches the stored audio bytes
@given(
    text=_TEXT,
    seed=st.integers(0, 2**32 - 1),
    seconds=st.integers(40, 60),
    strength=st.sampled_from([0.2, 0.3, 0.5]),
)
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
def test_job_hashes_match_stored_audio_bytes(
    text: str, seed: int, seconds: int, strength: float
) -> None:
    """**Validates: Requirements 8.11**"""
    with pytest.MonkeyPatch.context() as patch:
        env = Env(patch)
        rng = np.random.default_rng(seed)
        samples = rng.normal(0, 0.1, (1, seconds * 8000))
        data = WavHandler().encode(AudioBuffer(samples, 8000, SourceParams(16, "PCM_16")))
        key = f"{owner_prefix('uploads', OWNER)}p.wav"
        env.storage.objects[key] = data

        job = env.job(JobType.EMBED, key, {"text": text, "strength": strength})
        assert env.run(job) is Outcome.FINISHED

        done = env.get(job)
        assert done.status is JobStatus.FINISHED
        assert done.output_sha256 == sha256_hex(env.storage.objects[done.result_key])
        assert done.input_sha256 == sha256_hex(data)
