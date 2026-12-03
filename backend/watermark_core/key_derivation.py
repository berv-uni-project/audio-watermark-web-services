"""Key derivation for the Watermark_Key (Requirements 6.2 and 6.3).

HKDF-SHA256 (RFC 5869) turns the user's Watermark_Key into independent sub-keys. A sum of
character codes is never used. The pseudo-random stream is NumPy ``Generator(PCG64)`` seeded
from the HKDF output, so the same key gives the same sequence on every platform.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

import numpy as np

_HASH = hashlib.sha256
_HASH_LEN = _HASH().digest_size
_SALT = b"watermark-core/hkdf-salt/v1"
_KEY_LEN = 32  # 256 bits, above the 128-bit minimum of Requirement 6.3.
_INFO_SEED = b"watermark-core/v1/seed"
_INFO_MAC = b"watermark-core/v1/mac-key"
_INFO_SYNC = b"watermark-core/v1/sync-key"


def hkdf_extract(salt: bytes, input_key_material: bytes) -> bytes:
    """HKDF-Extract (RFC 5869, section 2.2)."""
    return hmac.new(salt or bytes(_HASH_LEN), input_key_material, _HASH).digest()


def hkdf_expand(pseudo_random_key: bytes, info: bytes, length: int) -> bytes:
    """HKDF-Expand (RFC 5869, section 2.3)."""
    if length <= 0 or length > 255 * _HASH_LEN:
        raise ValueError("invalid HKDF output length")
    blocks: list[bytes] = []
    previous = b""
    for counter in range(1, -(-length // _HASH_LEN) + 1):
        previous = hmac.new(
            pseudo_random_key, previous + info + bytes([counter]), _HASH
        ).digest()
        blocks.append(previous)
    return b"".join(blocks)[:length]


@dataclass(frozen=True)
class DerivedKeys:
    """Independent sub-keys derived from one Watermark_Key, each 32 bytes."""

    seed: bytes
    mac_key: bytes
    sync_key: bytes

    def generator(self, stream: bytes = b"") -> np.random.Generator:
        """Return a deterministic PCG64 generator seeded from ``seed``.

        ``stream`` selects an independent stream (for example one per purpose); the same
        ``stream`` value always gives the same sequence.
        """
        material = hkdf_expand(self.seed, b"watermark-core/v1/stream/" + stream, _KEY_LEN)
        return np.random.Generator(np.random.PCG64(int.from_bytes(material, "big")))


def derive(watermark_key: str) -> DerivedKeys:
    """Derive the seed, MAC key, and sync key from a Watermark_Key."""
    if not watermark_key:
        raise ValueError("watermark_key must not be empty")
    prk = hkdf_extract(_SALT, watermark_key.encode("utf-8"))
    return DerivedKeys(
        seed=hkdf_expand(prk, _INFO_SEED, _KEY_LEN),
        mac_key=hkdf_expand(prk, _INFO_MAC, _KEY_LEN),
        sync_key=hkdf_expand(prk, _INFO_SYNC, _KEY_LEN),
    )
