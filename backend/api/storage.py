"""Object storage access. The only module in the backend that imports boto3.

Two clients are built. The internal client (``S3_INTERNAL_ENDPOINT``) serves ``head``, ``delete``
and every other call the service makes itself. The signing client (``S3_PUBLIC_ENDPOINT``) is used
only by ``presign_put`` and ``presign_get``, so the host in a URL is one the caller can reach.
When an endpoint is unset, its client uses regional S3. Requirements 4.1, 4.2, 4.6, 4.8, 18.13,
18.14.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from api.settings import Settings

DEFAULT_PRESIGN_TTL_SECONDS = 900
_DEFAULT_ENDPOINT_REGION = "us-east-1"
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


def owner_prefix(root: str, owner: str) -> str:
    """Return the key prefix of ``owner`` below ``root``, for example ``uploads/<owner>/``.

    The owner is percent-encoded, so a subject such as ``auth0|123`` or one that holds ``/`` stays
    one path segment and cannot reach another owner's prefix.
    """
    return f"{root}/{quote(owner, safe='')}/"


@dataclass(frozen=True)
class ObjectInfo:
    """Metadata returned by ``head``."""

    size: int
    content_type: str | None
    etag: str | None


class Storage:
    """Pre-signed URL and object operations against one bucket."""

    def __init__(  # noqa: PLR0913  # pylint: disable=too-many-arguments
        self,
        bucket: str,
        *,
        internal_endpoint: str | None = None,
        public_endpoint: str | None = None,
        ttl_seconds: int = DEFAULT_PRESIGN_TTL_SECONDS,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        ca_bundle: str | None = None,
        region: str | None = None,
    ) -> None:
        if not bucket:
            raise ValueError("bucket must not be empty")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.bucket = bucket
        self.ttl_seconds = ttl_seconds
        self._internal = self._build_client(
            internal_endpoint, access_key_id, secret_access_key, ca_bundle, region
        )
        self._signer = self._build_client(
            public_endpoint, access_key_id, secret_access_key, ca_bundle, region
        )

    @staticmethod
    def _build_client(
        endpoint: str | None,
        access_key_id: str | None,
        secret_access_key: str | None,
        ca_bundle: str | None,
        region: str | None,
    ) -> Any:
        config = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"} if endpoint else {},
        )
        kwargs: dict[str, Any] = {"config": config}
        if endpoint:
            kwargs["endpoint_url"] = endpoint
            kwargs["region_name"] = region or _DEFAULT_ENDPOINT_REGION
            if ca_bundle:
                kwargs["verify"] = ca_bundle
        elif region:
            kwargs["region_name"] = region
        if access_key_id and secret_access_key:
            kwargs["aws_access_key_id"] = access_key_id
            kwargs["aws_secret_access_key"] = secret_access_key
        return boto3.client("s3", **kwargs)

    def presign_put(
        self, key: str, *, content_type: str | None = None, expires_in: int | None = None
    ) -> str:
        """Return a pre-signed PUT URL for ``key`` on the public endpoint."""
        params: dict[str, Any] = {"Bucket": self.bucket, "Key": key}
        if content_type:
            params["ContentType"] = content_type
        return self._signer.generate_presigned_url(
            "put_object", Params=params, ExpiresIn=expires_in or self.ttl_seconds, HttpMethod="PUT"
        )

    def presign_get(self, key: str, *, expires_in: int | None = None) -> str:
        """Return a pre-signed GET URL for ``key`` on the public endpoint."""
        return self._signer.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in or self.ttl_seconds,
            HttpMethod="GET",
        )

    def head(self, key: str) -> ObjectInfo | None:
        """Return object metadata, or None when the object does not exist."""
        try:
            resp = self._internal.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if str(exc.response.get("Error", {}).get("Code")) in _NOT_FOUND_CODES:
                return None
            raise
        return ObjectInfo(
            size=int(resp["ContentLength"]),
            content_type=resp.get("ContentType"),
            etag=resp.get("ETag"),
        )

    def get(self, key: str, max_bytes: int) -> bytes:
        """Return the object body. Raises ``ValueError`` when it is longer than ``max_bytes``."""
        resp = self._internal.get_object(Bucket=self.bucket, Key=key)
        body = resp["Body"].read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError("object is larger than max_bytes")
        return body

    def check_reachable(self) -> None:
        """Raise when the bucket cannot be reached through the internal client (Req 2.2)."""
        self._internal.head_bucket(Bucket=self.bucket)

    def delete(self, key: str) -> None:
        """Delete ``key``. Deleting a missing object is not an error."""
        self._internal.delete_object(Bucket=self.bucket, Key=key)


def storage_from_settings(settings: Settings | None = None) -> Storage:
    """Build a ``Storage`` from the Settings_Loader values."""
    if settings is None:
        from api.settings import get_settings  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

        settings = get_settings()
    return Storage(
        settings.s3_bucket,
        internal_endpoint=settings.s3_internal_endpoint,
        public_endpoint=settings.s3_public_endpoint,
        ttl_seconds=settings.presign_ttl_seconds,
        ca_bundle=os.environ.get("AWS_CA_BUNDLE") or None,
    )
