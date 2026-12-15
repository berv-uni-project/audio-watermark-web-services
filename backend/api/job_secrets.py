"""Short-lived, encrypted hand-over of the Watermark_Key to the Worker.

Requirements 3.6, 8.12, 17.9. The key is not stored in PostgreSQL and not in the Celery message,
which carries only ``job_id`` and ``owner_id``. The API writes one Redis entry per Job:

* name ``wmkey:<job_id>``, value a Fernet token, expiry ``KEY_ENTRY_TTL_SECONDS``;
* the encryption key is derived from ``SECRET_KEY`` with HKDF-SHA256, so a read of Redis alone
  does not reveal the Watermark_Key;
* the clear text is JSON: ``watermark_key`` and the request parameters that are not columns of
  the Job (``text``, ``strength``, ``image_mode``, ``image_size`` and ``image_width`` and
  ``image_height``).

The Worker reads the entry with :func:`open_entry` and deletes it when the Job reaches
``finished`` or ``failed``.
"""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

KEY_ENTRY_PREFIX = "wmkey:"
_HKDF_INFO = b"watermark-key-entry-v1"


def entry_name(job_id: uuid.UUID | str) -> str:
    """Redis name of the entry of ``job_id``."""
    return f"{KEY_ENTRY_PREFIX}{job_id}"


def _fernet(secret: str) -> Fernet:
    raw = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_HKDF_INFO).derive(
        secret.encode("utf-8")
    )
    return Fernet(base64.urlsafe_b64encode(raw))


def seal_entry(secret: str, data: dict[str, Any]) -> bytes:
    """Encrypt ``data`` for storage in Redis."""
    return _fernet(secret).encrypt(json.dumps(data, separators=(",", ":")).encode("utf-8"))


def open_entry(secret: str, token: bytes | str) -> dict[str, Any]:
    """Decrypt an entry. Raises ``cryptography.fernet.InvalidToken`` for a foreign or bad one."""
    return json.loads(_fernet(secret).decrypt(token))


class KeyEntryStore:
    """Writes and removes the Redis entries. ``redis`` is a ``redis.asyncio.Redis``."""

    def __init__(self, redis: Any, secret: str, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._redis = redis
        self._secret = secret
        self._ttl = ttl_seconds

    async def put(self, job_id: uuid.UUID, data: dict[str, Any]) -> None:
        """Store the entry with an expiry."""
        await self._redis.set(entry_name(job_id), seal_entry(self._secret, data), ex=self._ttl)

    async def delete(self, job_id: uuid.UUID) -> None:
        """Remove the entry."""
        await self._redis.delete(entry_name(job_id))
