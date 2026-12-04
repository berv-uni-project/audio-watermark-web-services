"""Unit and structural tests for the core (Requirements 9.7, 9.9, 17.2, 17.15).

* The legacy ``test_embedder.py`` cases, ported to the ``dwt-legacy-v1`` algorithm.
* An import lint: ``watermark_core`` must not import web, ORM, queue or cloud frameworks.
* A dummy format handler: a new format needs no change in the Embedder or Extractor.
"""

from __future__ import annotations

import ast
import struct
from pathlib import Path

import numpy as np
import pytest
from watermark_core import (
    AudioBuffer,
    AudioFormatHandler,
    DecodeFailed,
    ExtractStatus,
    FormatRegistry,
    InsufficientCapacity,
    LegacyDwtEmbedder,
    LegacyDwtExtractor,
    Payload,
    PayloadType,
    RobustnessProfile,
    SourceParams,
    SpreadSpectrumEmbedder,
    SpreadSpectrumExtractor,
    UnsupportedFormat,
    default_registry,
    derive,
    encode,
    get_profile,
    legacy_image_size,
)

CORE_DIR = Path(__file__).resolve().parents[1] / "watermark_core"
SAMPLE_WAV = Path(__file__).resolve().parent / "data" / "sample" / "sample1.wav"

FORBIDDEN_ROOTS = {"fastapi", "pydantic", "sqlalchemy", "celery", "boto3"}


# --------------------------------------------------------------------------------------
# Port of the legacy test_embedder.py cases (dwt-legacy-v1)
# --------------------------------------------------------------------------------------

LEGACY_KEY = "HELLO-legacy-key"
LEGACY_PROFILE = get_profile("standard")


def _legacy_sample() -> AudioBuffer:
    """Load the legacy sample WAV through the core WAV handler, 1 channel, trimmed for speed."""
    if not SAMPLE_WAV.exists():
        pytest.skip("sample1.wav is not available")
    _, audio = default_registry().decode(SAMPLE_WAV.read_bytes())
    return audio


def test_legacy_embed_changes_audio_and_keeps_shape() -> None:
    """Legacy ``test_embed``: embedding gives a watermarked copy of the same audio."""
    audio = _legacy_sample()
    keys = derive(LEGACY_KEY)
    bits = encode(Payload.text("HELLO"), keys, LEGACY_PROFILE.ecc_rate)
    try:
        marked = LegacyDwtEmbedder().embed(audio, bits, keys, LEGACY_PROFILE)
    except InsufficientCapacity:
        pytest.skip("sample1.wav is too short for the legacy scheme")
    assert marked.samples.shape == audio.samples.shape
    assert marked.sample_rate == audio.sample_rate
    assert marked.source == audio.source
    assert not np.array_equal(marked.samples[0], audio.samples[0])
    # The legacy scheme leaves the other channels alone.
    assert np.array_equal(marked.samples[1:], audio.samples[1:])


def test_legacy_extract_recovers_payload_non_blind() -> None:
    """Legacy ``test_extract``: extraction with the original audio and the image size."""
    rng = np.random.default_rng(11)
    rate = 8000
    audio = AudioBuffer(
        rng.normal(0.0, 0.1, (1, 30 * rate)), rate, SourceParams(bit_depth=16, subtype="PCM_16")
    )
    keys = derive(LEGACY_KEY)
    bits = encode(Payload.text("HELLO"), keys, LEGACY_PROFILE.ecc_rate)
    marked = LegacyDwtEmbedder().embed(audio, bits, keys, LEGACY_PROFILE)
    extractor = LegacyDwtExtractor(image_size=legacy_image_size(bits.size))
    result = extractor.extract(marked, keys, audio, LEGACY_PROFILE)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload_type is PayloadType.TEXT
    assert result.payload == "HELLO"


def test_legacy_extract_with_wrong_key_is_not_found() -> None:
    """A wrong key finds no legacy watermark."""
    rng = np.random.default_rng(12)
    rate = 8000
    audio = AudioBuffer(
        rng.normal(0.0, 0.1, (1, 30 * rate)), rate, SourceParams(bit_depth=16, subtype="PCM_16")
    )
    keys = derive(LEGACY_KEY)
    bits = encode(Payload.text("HELLO"), keys, LEGACY_PROFILE.ecc_rate)
    marked = LegacyDwtEmbedder().embed(audio, bits, keys, LEGACY_PROFILE)
    extractor = LegacyDwtExtractor(image_size=legacy_image_size(bits.size))
    result = extractor.extract(marked, derive("a different key"), audio, LEGACY_PROFILE)
    assert result.status is ExtractStatus.NOT_FOUND


# --------------------------------------------------------------------------------------
# Import lint (Requirement 17.2)
# --------------------------------------------------------------------------------------


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_core_has_python_files_to_scan() -> None:
    """Scanning an empty directory would make the lint pass vacuously."""
    assert len(list(CORE_DIR.rglob("*.py"))) > 5


def test_core_does_not_import_frameworks() -> None:
    """No module in watermark_core imports a forbidden framework."""
    offenders = {
        str(path.relative_to(CORE_DIR)): sorted(_imported_roots(path) & FORBIDDEN_ROOTS)
        for path in CORE_DIR.rglob("*.py")
        if _imported_roots(path) & FORBIDDEN_ROOTS
    }
    assert not offenders, f"watermark_core imports forbidden frameworks: {offenders}"


def test_import_lint_detects_a_forbidden_import(tmp_path: Path) -> None:
    """The scanner itself must catch plain, aliased, nested and from-imports."""
    sample = tmp_path / "bad.py"
    sample.write_text(
        "import os\nimport celery.app as c\nfrom fastapi import FastAPI\n"
        "def f():\n    import boto3\n    from sqlalchemy.orm import Session\n"
        "    from pydantic import BaseModel\n",
        encoding="utf-8",
    )
    assert _imported_roots(sample) & FORBIDDEN_ROOTS == FORBIDDEN_ROOTS


# --------------------------------------------------------------------------------------
# Dummy handler (Requirements 9.7, 9.9)
# --------------------------------------------------------------------------------------

_DUMMY_MAGIC = b"DUMY"


class DummyHandler(AudioFormatHandler):
    """A made-up container: magic, rate (u32), channels (u16), then float32 interleaved."""

    name = "dummy"
    extensions = (".dum",)
    mime_types = ("audio/x-dummy",)
    lossy = False
    head_size = 4

    def detect(self, head: bytes) -> bool:
        """Match the dummy magic bytes."""
        return head[:4] == _DUMMY_MAGIC

    def decode(self, data: bytes) -> AudioBuffer:
        """Decode the dummy container."""
        if len(data) < 10 or not self.detect(data[:4]):
            raise DecodeFailed("The dummy file is malformed.")
        rate, channels = struct.unpack_from("<IH", data, 4)
        body = np.frombuffer(data[10:], dtype="<f4").astype(np.float64)
        samples = body.reshape(-1, channels).T
        return AudioBuffer(
            np.ascontiguousarray(samples), rate, SourceParams(bit_depth=32, subtype="FLOAT")
        )

    def encode(self, buffer: AudioBuffer) -> bytes:
        """Encode into the dummy container."""
        header = _DUMMY_MAGIC + struct.pack("<IH", buffer.sample_rate, buffer.channels)
        return header + buffer.samples.T.astype("<f4").tobytes()


def _dummy_file(seconds: float = 8.0, rate: int = 8000) -> bytes:
    """Build a dummy-format file of random noise."""
    rng = np.random.default_rng(5)
    samples = rng.normal(0.0, 0.1, (1, int(seconds * rate)))
    buffer = AudioBuffer(samples, rate, SourceParams(bit_depth=32, subtype="FLOAT"))
    return DummyHandler().encode(buffer)


def test_dummy_handler_registers_and_is_detected_by_content() -> None:
    """A new handler registers and is found by content sniffing."""
    registry = FormatRegistry()  # isolated: the default registry is never touched
    registry.register(DummyHandler())
    data = _dummy_file()
    assert registry.detect(data).name == "dummy"
    assert [info.name for info in registry.supported()] == ["dummy"]
    with pytest.raises(UnsupportedFormat):
        registry.detect(b"RIFF0000WAVE")
    with pytest.raises(ValueError, match="already registered"):
        registry.register(DummyHandler())


def test_default_registry_is_unaffected_by_dummy_registration() -> None:
    """Each default_registry() call returns a fresh registry."""
    registry = default_registry()
    registry.register(DummyHandler())
    assert {info.name for info in default_registry().supported()} == {"wav"}


def test_embedder_and_extractor_work_unchanged_on_dummy_pcm() -> None:
    """The stock Embedder and Extractor round-trip audio from a dummy format."""
    registry = default_registry()
    registry.register(DummyHandler())
    handler, audio = registry.decode(_dummy_file())
    assert handler.name == "dummy"

    profile = RobustnessProfile(
        name="dummy-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
    )
    keys = derive("dummy handler key")
    payload = Payload.text("any format")
    bits = encode(payload, keys, profile.ecc_rate)

    marked = SpreadSpectrumEmbedder().embed(audio, bits, keys, profile)
    assert marked.samples.shape == audio.samples.shape

    # The marked audio goes back through the same handler and is still extractable.
    reloaded_handler, reloaded = registry.decode(handler.encode(marked))
    assert reloaded_handler.name == "dummy"
    result = SpreadSpectrumExtractor().extract(reloaded, keys, None, profile)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == "any format"
