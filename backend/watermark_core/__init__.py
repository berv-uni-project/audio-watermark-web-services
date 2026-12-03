"""Framework-free watermarking core.

Imports only numpy, scipy, a Reed-Solomon library, and the standard library (Requirement 17.2).
"""

from .algorithms import Embedder, Extractor
from .capacity import (
    CapacityResult,
    PayloadDescription,
    capacity_bits,
    check,
    ensure_fits,
    min_duration_s,
    required_bits,
)
from .codec import Payload, decode, encode
from .compressor import PayloadCompressor
from .dwt_legacy import LegacyDwtEmbedder, LegacyDwtExtractor, legacy_image_size
from .errors import (
    BodyDecodeFailed,
    DecodeFailed,
    HeaderDecodeFailed,
    InsufficientCapacity,
    InvalidPayload,
    InvalidStrength,
    UnsupportedFormat,
    WatermarkError,
)
from .formats import (
    AudioFormatHandler,
    FormatInfo,
    FormatRegistry,
    WavHandler,
    default_registry,
)
from .key_derivation import DerivedKeys, derive
from .profiles import (
    DEFAULT_PROFILE_NAME,
    InvalidProfileConfig,
    RobustnessProfile,
    UnknownProfile,
    get_profile,
    load_profiles,
    validate_strength,
)
from .registry import (
    AlgorithmNotAvailable,
    AlgorithmRegistry,
    UnknownAlgorithm,
    default_algorithm_registry,
)
from .ss_v1 import SpreadSpectrumEmbedder
from .ss_v1_extractor import SpreadSpectrumExtractor
from .types import (
    AudioBuffer,
    ExtractResult,
    ExtractStatus,
    Image,
    ImageMode,
    PayloadType,
    ReferenceId,
    SourceParams,
)

__all__ = [
    "DEFAULT_PROFILE_NAME",
    "AlgorithmNotAvailable",
    "AlgorithmRegistry",
    "AudioBuffer",
    "AudioFormatHandler",
    "BodyDecodeFailed",
    "CapacityResult",
    "DecodeFailed",
    "DerivedKeys",
    "Embedder",
    "ExtractResult",
    "ExtractStatus",
    "Extractor",
    "FormatInfo",
    "FormatRegistry",
    "HeaderDecodeFailed",
    "Image",
    "ImageMode",
    "InsufficientCapacity",
    "InvalidPayload",
    "InvalidProfileConfig",
    "InvalidStrength",
    "LegacyDwtEmbedder",
    "LegacyDwtExtractor",
    "Payload",
    "PayloadCompressor",
    "PayloadDescription",
    "PayloadType",
    "ReferenceId",
    "RobustnessProfile",
    "SourceParams",
    "SpreadSpectrumEmbedder",
    "SpreadSpectrumExtractor",
    "UnknownAlgorithm",
    "UnknownProfile",
    "UnsupportedFormat",
    "WatermarkError",
    "WavHandler",
    "default_algorithm_registry",
    "default_registry",
    "derive",
    "legacy_image_size",
    "capacity_bits",
    "check",
    "decode",
    "encode",
    "ensure_fits",
    "get_profile",
    "load_profiles",
    "min_duration_s",
    "required_bits",
    "validate_strength",
]
