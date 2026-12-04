"""Algorithm protocols (design document, "Core library" table).

One implementation exists per algorithm id and version. The registry (a later task) maps ids
to these implementations.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np

from .key_derivation import DerivedKeys
from .profiles import RobustnessProfile
from .types import AudioBuffer, ExtractResult


class Embedder(Protocol):  # pylint: disable=too-few-public-methods  # one-method protocol
    """Writes an encoded bit sequence into audio."""

    algorithm_id: str

    def embed(
        self,
        audio: AudioBuffer,
        bits: np.ndarray,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> AudioBuffer:
        """Return a watermarked copy of ``audio``. Must be a pure function of its inputs."""
        ...


class Extractor(Protocol):  # pylint: disable=too-few-public-methods  # one-method protocol
    """Reads a Payload back from audio."""

    algorithm_id: str

    def extract(
        self,
        audio: AudioBuffer,
        keys: DerivedKeys,
        original: AudioBuffer | None = None,
        profile: RobustnessProfile | None = None,
    ) -> ExtractResult:
        """Return the extraction result. ``profile`` defaults to the default profile."""
        ...
