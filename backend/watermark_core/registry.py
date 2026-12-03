"""The Algorithm_Registry (Requirements 6.16 to 6.20).

It maps algorithm ids to Embedders and header versions to Extractors.

* ``ss-v1`` is the default. It is used when no algorithm is named (Requirement 6.18).
* The Extractor is chosen by the algorithm version in the watermark header (Requirement 6.16).
* ``dwt-legacy-v1`` is selectable by name and is never the default (Requirement 6.19). Its
  watermark has no header, so its Extractor is chosen by id, and it needs the image size.
* ``qim-v1`` is only *reserved* (Requirement 6.20). It appears in ``reserved_ids`` and raises
  ``AlgorithmNotAvailable`` until an implementation is registered.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import codec, dwt_legacy, ss_v1
from .algorithms import Embedder, Extractor
from .dwt_legacy import LegacyDwtEmbedder, LegacyDwtExtractor
from .errors import WatermarkError
from .ss_v1 import SpreadSpectrumEmbedder
from .ss_v1_extractor import SpreadSpectrumExtractor

DEFAULT_ALGORITHM_ID = ss_v1.ALGORITHM_ID
LEGACY_ALGORITHM_ID = dwt_legacy.ALGORITHM_ID
QIM_ALGORITHM_ID = "qim-v1"

EmbedderFactory = Callable[[], Embedder]
ExtractorFactory = Callable[..., Extractor]


class UnknownAlgorithm(WatermarkError):  # noqa: N818
    """The algorithm id or header version is not registered."""

    code = "unknown_algorithm"
    default_message = "The watermark algorithm is not known."


class AlgorithmNotAvailable(WatermarkError):  # noqa: N818
    """The algorithm id is reserved, but no implementation is registered."""

    code = "algorithm_not_available"
    default_message = "The watermark algorithm is not available."


@dataclass(frozen=True)
class _Entry:
    embedder: EmbedderFactory
    extractor: ExtractorFactory


class AlgorithmRegistry:
    """Registry of watermark algorithms."""

    def __init__(self, default_id: str = DEFAULT_ALGORITHM_ID) -> None:
        self._default_id = default_id
        self._entries: dict[str, _Entry] = {}
        self._versions: dict[int, str] = {}
        self._reserved: set[str] = set()

    @property
    def default_id(self) -> str:
        """Id used when a request names no algorithm."""
        return self._default_id

    @property
    def ids(self) -> tuple[str, ...]:
        """Ids with an implementation."""
        return tuple(self._entries)

    @property
    def reserved_ids(self) -> tuple[str, ...]:
        """Ids that are reserved and have no implementation yet."""
        return tuple(sorted(self._reserved))

    def register(
        self,
        algorithm_id: str,
        embedder: EmbedderFactory,
        extractor: ExtractorFactory,
        header_version: int | None = None,
    ) -> None:
        """Register an algorithm.

        ``header_version`` is the value of the header's algorithm-version field that selects
        this algorithm's Extractor. Algorithms without a header leave it None.
        """
        if algorithm_id in self._entries:
            raise ValueError(f"algorithm {algorithm_id!r} is already registered")
        if header_version is not None and header_version in self._versions:
            raise ValueError(f"header version {header_version} is already registered")
        self._entries[algorithm_id] = _Entry(embedder, extractor)
        self._reserved.discard(algorithm_id)
        if header_version is not None:
            self._versions[header_version] = algorithm_id

    def reserve(self, algorithm_id: str) -> None:
        """Reserve an id that has no implementation yet."""
        if algorithm_id in self._entries:
            raise ValueError(f"algorithm {algorithm_id!r} is already registered")
        self._reserved.add(algorithm_id)

    def get_embedder(self, algorithm_id: str | None = None) -> Embedder:
        """Return the Embedder for ``algorithm_id``, or the default when it is None."""
        return self._entry(algorithm_id or self._default_id).embedder()

    def get_extractor(self, version: int | str | None = None, **options: Any) -> Extractor:
        """Return the Extractor for a header ``version`` (int) or an algorithm id (str).

        None selects the default algorithm. ``options`` go to the Extractor factory, for
        example ``image_size`` for ``dwt-legacy-v1``.
        """
        if version is None:
            algorithm_id = self._default_id
        elif isinstance(version, str):
            algorithm_id = version
        elif version in self._versions:
            algorithm_id = self._versions[version]
        else:
            raise UnknownAlgorithm(f"No algorithm has header version {version}.")
        return self._entry(algorithm_id).extractor(**options)

    def _entry(self, algorithm_id: str) -> _Entry:
        entry = self._entries.get(algorithm_id)
        if entry is not None:
            return entry
        if algorithm_id in self._reserved:
            raise AlgorithmNotAvailable(f"The algorithm {algorithm_id} is not available.")
        raise UnknownAlgorithm(f"The algorithm {algorithm_id} is not known.")


def default_algorithm_registry() -> AlgorithmRegistry:
    """Return a registry with ``ss-v1`` (default), ``dwt-legacy-v1``, and reserved ``qim-v1``."""
    registry = AlgorithmRegistry()
    registry.register(
        ss_v1.ALGORITHM_ID,
        SpreadSpectrumEmbedder,
        SpreadSpectrumExtractor,
        header_version=codec.ALGORITHM_VERSION,
    )
    registry.register(LEGACY_ALGORITHM_ID, LegacyDwtEmbedder, LegacyDwtExtractor)
    registry.reserve(QIM_ALGORITHM_ID)
    return registry
