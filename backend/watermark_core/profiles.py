"""Robustness_Profiles (Requirement 16.1).

Each profile defines a Net_Bit_Rate, embedding strength, spreading factor, and ECC rate. The
built-in values are starting assumptions. Requirement 16.2 replaces the Net_Bit_Rate with the
value measured by the Robustness_Suite, and Requirement 1.8 reads them from configuration.
The core library stays framework-free, so configuration arrives as a plain string mapping
(for example ``os.environ`` or a settings export).

Configuration keys have the form ``PROFILE_<NAME>_<FIELD>``, where ``<FIELD>`` is one of
``NET_BIT_RATE``, ``STRENGTH``, ``SPREADING_FACTOR``, ``ECC_RATE``, or ``LOSSY_TOLERANT``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from .errors import InvalidStrength, WatermarkError

DEFAULT_PROFILE_NAME = "standard"

#: Documented range of the embedding strength (relative amplitude of the spread sequence).
MIN_STRENGTH = 0.001
MAX_STRENGTH = 0.5


class UnknownProfile(WatermarkError):  # noqa: N818
    """A Robustness_Profile name is not defined."""

    code = "unknown_profile"
    default_message = "The robustness profile is not defined."


class InvalidProfileConfig(WatermarkError):  # noqa: N818
    """Profile configuration values are missing, malformed, or out of range."""

    code = "invalid_profile_config"
    default_message = "The robustness profile configuration is not valid."


@dataclass(frozen=True)
class RobustnessProfile:
    """Trade-off between capacity and robustness."""

    name: str
    net_bit_rate: float
    strength: float
    spreading_factor: int
    ecc_rate: float
    lossy_tolerant: bool = False

    def __post_init__(self) -> None:
        if not self.name:
            raise InvalidProfileConfig("A profile needs a name.")
        if not math.isfinite(self.net_bit_rate) or self.net_bit_rate <= 0:
            raise InvalidProfileConfig(f"Profile {self.name}: NET_BIT_RATE must be positive.")
        if self.spreading_factor < 1:
            raise InvalidProfileConfig(f"Profile {self.name}: SPREADING_FACTOR must be >= 1.")
        if not 0 < self.ecc_rate < 1:
            raise InvalidProfileConfig(f"Profile {self.name}: ECC_RATE must be in (0, 1).")
        validate_strength(self.strength)

    def with_strength(self, strength: float) -> RobustnessProfile:
        """Return a copy with a user-supplied strength, rejecting values out of range."""
        validate_strength(strength)
        return replace(self, strength=strength)


def validate_strength(strength: float) -> float:
    """Return ``strength`` if it lies within the documented range, else raise."""
    if not math.isfinite(strength) or not MIN_STRENGTH <= strength <= MAX_STRENGTH:
        raise InvalidStrength(f"The strength must be between {MIN_STRENGTH} and {MAX_STRENGTH}.")
    return strength


#: Built-in defaults, used for any field that configuration does not override.
_DEFAULTS: dict[str, dict[str, float | int | bool]] = {
    "light": {
        "net_bit_rate": 200.0,
        "strength": 0.01,
        "spreading_factor": 64,
        "ecc_rate": 0.75,
        "lossy_tolerant": False,
    },
    "standard": {
        "net_bit_rate": 100.0,
        "strength": 0.02,
        "spreading_factor": 128,
        "ecc_rate": 0.5,
        "lossy_tolerant": False,
    },
    "robust": {
        "net_bit_rate": 50.0,
        "strength": 0.04,
        "spreading_factor": 256,
        "ecc_rate": 0.33,
        "lossy_tolerant": True,
    },
}

_PREFIX = "PROFILE_"
_FIELDS = ("NET_BIT_RATE", "STRENGTH", "SPREADING_FACTOR", "ECC_RATE", "LOSSY_TOLERANT")


def _parse(name: str, field: str, raw: str) -> float | int | bool:
    try:
        if field == "SPREADING_FACTOR":
            return int(raw)
        if field == "LOSSY_TOLERANT":
            lowered = raw.strip().lower()
            if lowered not in {"true", "false", "1", "0"}:
                raise ValueError(raw)
            return lowered in {"true", "1"}
        return float(raw)
    except ValueError:
        key = f"{_PREFIX}{name.upper()}_{field}"
        raise InvalidProfileConfig(f"The value of {key} is malformed.") from None


def load_profiles(config: Mapping[str, str] | None = None) -> dict[str, RobustnessProfile]:
    """Build the profile table from built-in defaults plus configuration overrides.

    Overrides use ``PROFILE_<NAME>_<FIELD>`` keys. A name that is not built in defines a new
    profile, which must then set every field except ``LOSSY_TOLERANT``.
    """
    config = config or {}
    values: dict[str, dict[str, float | int | bool]] = {
        name: dict(fields) for name, fields in _DEFAULTS.items()
    }
    for key, raw in config.items():
        if not key.startswith(_PREFIX):
            continue
        rest = key[len(_PREFIX) :]
        for field in _FIELDS:
            if rest.endswith("_" + field) and len(rest) > len(field) + 1:
                name = rest[: -(len(field) + 1)].lower()
                values.setdefault(name, {})[field.lower()] = _parse(name, field, raw)
                break

    profiles: dict[str, RobustnessProfile] = {}
    for name, fields in values.items():
        try:
            profiles[name] = RobustnessProfile(name=name, **fields)  # type: ignore[arg-type]
        except TypeError:
            raise InvalidProfileConfig(
                f"Profile {name} does not define every required field."
            ) from None
    return profiles


def get_profile(
    name: str, profiles: Mapping[str, RobustnessProfile] | None = None
) -> RobustnessProfile:
    """Look up a profile by name, using the built-in table when none is given."""
    table = profiles if profiles is not None else load_profiles()
    try:
        return table[name]
    except KeyError:
        raise UnknownProfile(f"The robustness profile '{name}' is not defined.") from None
