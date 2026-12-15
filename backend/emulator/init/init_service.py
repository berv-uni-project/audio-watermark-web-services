"""Init_Service: prepare the Local_Emulator bucket and lifecycle rule.

The Local_Emulator keeps state in memory only, so this one-shot script runs on every start. It
runs these steps in order and exits non-zero, naming the failed step, when any of them fails:

1. ``wait``: poll ``/__admin/health`` over HTTPS until it answers 200.
2. ``create-bucket``: create the bucket, or accept that it already exists.
3. ``put-lifecycle``: store one Expiration rule with a Days value and a Prefix filter.
4. ``read-back``: read the rule back and compare it with what was written.
5. ``probe``: write a probe object under the prefix and require an ``x-amz-expiration`` header.
6. ``delete-probe``: delete the probe object.

Every step is safe to repeat. The rule has a fixed ID and replaces the bucket configuration, so a
second run leaves the same state. Credentials and the CA come from the standard AWS environment
variables (``AWS_SHARED_CREDENTIALS_FILE``, ``AWS_CA_BUNDLE`` and so on). Nothing is hard-coded.

Configuration (environment): ``S3_INTERNAL_ENDPOINT`` and ``S3_BUCKET`` are required.
``LIFECYCLE_DAYS`` (default 30), ``LIFECYCLE_PREFIX`` (default ``uploads/``), ``AWS_REGION``
(default ``us-east-1``) and ``INIT_WAIT_TIMEOUT_SECONDS`` (default 60) are optional.

Requirements 4.9, 18.11, 18.25.
"""

from __future__ import annotations

import contextlib
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

RULE_ID = "expire-objects"
DEFAULT_DAYS = 30
DEFAULT_PREFIX = "uploads/"
DEFAULT_REGION = "us-east-1"
DEFAULT_WAIT_SECONDS = 60.0
HEALTH_PATH = "/__admin/health"
_EXISTING_BUCKET_CODES = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})


class InitError(Exception):
    """A named Init_Service step failed."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(f"{step}: {message}")
        self.step = step
        self.message = message


@dataclass(frozen=True)
class InitConfig:
    """Validated Init_Service settings."""

    endpoint: str
    bucket: str
    days: int = DEFAULT_DAYS
    prefix: str = DEFAULT_PREFIX
    region: str = DEFAULT_REGION
    wait_seconds: float = DEFAULT_WAIT_SECONDS
    ca_bundle: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> InitConfig:
        """Read and validate settings; raise ``InitError('config', ...)`` when invalid."""
        endpoint = env.get("S3_INTERNAL_ENDPOINT", "").strip()
        bucket = env.get("S3_BUCKET", "").strip()
        if not endpoint or not bucket:
            raise InitError("config", "S3_INTERNAL_ENDPOINT and S3_BUCKET must be set")
        if urlsplit(endpoint).scheme != "https":
            raise InitError("config", "S3_INTERNAL_ENDPOINT must be an https URL")
        try:
            days = int(env.get("LIFECYCLE_DAYS", str(DEFAULT_DAYS)))
            wait_seconds = float(env.get("INIT_WAIT_TIMEOUT_SECONDS", str(DEFAULT_WAIT_SECONDS)))
        except ValueError as exc:
            raise InitError("config", f"invalid number: {exc}") from exc
        prefix = env.get("LIFECYCLE_PREFIX", DEFAULT_PREFIX)
        if days < 1:
            raise InitError("config", "LIFECYCLE_DAYS must be at least 1")
        if not prefix:
            raise InitError("config", "LIFECYCLE_PREFIX must not be empty")
        return cls(
            endpoint=endpoint.rstrip("/"),
            bucket=bucket,
            days=days,
            prefix=prefix,
            region=env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION") or DEFAULT_REGION,
            wait_seconds=wait_seconds,
            ca_bundle=env.get("AWS_CA_BUNDLE") or None,
        )


def build_client(config: InitConfig) -> Any:
    """Build the S3 client for the internal endpoint with path-style addressing."""
    return boto3.client(
        "s3",
        endpoint_url=config.endpoint,
        region_name=config.region,
        verify=config.ca_bundle or True,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def wait_for_emulator(config: InitConfig, *, sleep: Any = time.sleep) -> None:
    """Poll the health endpoint until it returns HTTP 200 or the timeout passes."""
    url = config.endpoint + HEALTH_PATH
    context = ssl.create_default_context(cafile=config.ca_bundle)
    deadline = time.monotonic() + config.wait_seconds
    last_error = "no response"
    while True:
        try:
            # Scheme is validated as https in InitConfig.from_env.
            with urllib.request.urlopen(url, timeout=5, context=context) as response:  # noqa: S310
                if response.status == 200:
                    return
                last_error = f"HTTP {response.status}"
        except (OSError, urllib.error.URLError) as exc:
            last_error = str(exc)
        if time.monotonic() >= deadline:
            raise InitError(
                "wait", f"emulator not ready after {config.wait_seconds:g}s: {last_error}"
            )
        sleep(1)


def _error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


def create_bucket(client: Any, config: InitConfig) -> None:
    """Create the bucket. An existing bucket is not an error."""
    params: dict[str, Any] = {"Bucket": config.bucket}
    if config.region != DEFAULT_REGION:
        params["CreateBucketConfiguration"] = {"LocationConstraint": config.region}
    try:
        client.create_bucket(**params)
    except ClientError as exc:
        if _error_code(exc) not in _EXISTING_BUCKET_CODES:
            raise InitError("create-bucket", str(exc)) from exc
    except BotoCoreError as exc:
        raise InitError("create-bucket", str(exc)) from exc


def lifecycle_configuration(config: InitConfig) -> dict[str, Any]:
    """Return the single Expiration rule with a Days value and a Prefix filter."""
    return {
        "Rules": [
            {
                "ID": RULE_ID,
                "Status": "Enabled",
                "Filter": {"Prefix": config.prefix},
                "Expiration": {"Days": config.days},
            }
        ]
    }


def put_lifecycle(client: Any, config: InitConfig) -> None:
    """Store the lifecycle rule. The call replaces any earlier configuration."""
    try:
        client.put_bucket_lifecycle_configuration(
            Bucket=config.bucket, LifecycleConfiguration=lifecycle_configuration(config)
        )
    except (ClientError, BotoCoreError) as exc:
        raise InitError("put-lifecycle", str(exc)) from exc


def _rule_prefix(rule: Mapping[str, Any]) -> str | None:
    """Return the prefix of a rule in either the ``Filter`` or the legacy ``Prefix`` form."""
    filter_part = rule.get("Filter") or {}
    if "Prefix" in filter_part:
        return str(filter_part["Prefix"])
    legacy = rule.get("Prefix")
    return None if legacy is None else str(legacy)


def read_back_lifecycle(client: Any, config: InitConfig) -> None:
    """Read the rule back and require exactly one enabled rule with the configured values."""
    try:
        rules = client.get_bucket_lifecycle_configuration(Bucket=config.bucket).get("Rules", [])
    except (ClientError, BotoCoreError) as exc:
        raise InitError("read-back", str(exc)) from exc
    if len(rules) != 1:
        raise InitError("read-back", f"expected exactly one lifecycle rule, found {len(rules)}")
    rule = rules[0]
    days = (rule.get("Expiration") or {}).get("Days")
    problems = []
    if rule.get("Status") != "Enabled":
        problems.append(f"status {rule.get('Status')!r}")
    if days != config.days:
        problems.append(f"Days {days!r} (expected {config.days})")
    if _rule_prefix(rule) != config.prefix:
        problems.append(f"Prefix {_rule_prefix(rule)!r} (expected {config.prefix!r})")
    if problems:
        raise InitError("read-back", "stored rule differs: " + ", ".join(problems))


def probe_expiration(client: Any, config: InitConfig) -> str:
    """Write a probe object under the prefix and require ``x-amz-expiration`` on it.

    Return the probe key. The caller deletes it. The object is written under the rule prefix,
    so the header proves that the emulator applies the stored rule to new objects.
    """
    key = f"{config.prefix}init-probe-{uuid.uuid4().hex}"
    try:
        client.put_object(Bucket=config.bucket, Key=key, Body=b"init-probe")
    except (ClientError, BotoCoreError) as exc:
        raise InitError("probe", f"put_object failed: {exc}") from exc
    try:
        expiration = client.head_object(Bucket=config.bucket, Key=key).get("Expiration")
        if not expiration or "expiry-date" not in expiration:
            raise InitError("probe", f"x-amz-expiration missing or malformed: {expiration!r}")
    except (ClientError, BotoCoreError, InitError) as exc:
        _discard_probe(client, config, key)
        if isinstance(exc, InitError):
            raise
        raise InitError("probe", f"head_object failed: {exc}") from exc
    return key


def _discard_probe(client: Any, config: InitConfig, key: str) -> None:
    """Best-effort removal of a probe object after a failed probe."""
    with contextlib.suppress(ClientError, BotoCoreError):
        client.delete_object(Bucket=config.bucket, Key=key)


def delete_probe(client: Any, config: InitConfig, key: str) -> None:
    """Delete the probe object."""
    try:
        client.delete_object(Bucket=config.bucket, Key=key)
    except (ClientError, BotoCoreError) as exc:
        raise InitError("delete-probe", str(exc)) from exc


def run(config: InitConfig, client: Any | None = None) -> None:
    """Run every step. Raise ``InitError`` naming the first failed step."""
    wait_for_emulator(config)
    s3 = client if client is not None else build_client(config)
    create_bucket(s3, config)
    put_lifecycle(s3, config)
    read_back_lifecycle(s3, config)
    key = probe_expiration(s3, config)
    delete_probe(s3, config, key)


def main(env: Mapping[str, str] | None = None) -> int:
    """Entry point. Return 0 on success, 1 after printing the failed step to stderr."""
    try:
        run(InitConfig.from_env(os.environ if env is None else env))
    except InitError as exc:
        print(f"init-service FAILED at step '{exc.step}': {exc.message}", file=sys.stderr)
        return 1
    print("init-service OK: bucket, lifecycle rule and x-amz-expiration verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
