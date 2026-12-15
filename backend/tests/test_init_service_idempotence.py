"""Property test: Init_Service is idempotent (Requirements 18.11, 18.25)."""

from __future__ import annotations

import copy
from typing import Any
from unittest import mock

from botocore.exceptions import ClientError
from emulator.init import init_service as svc
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

BUCKET = "test-bucket"
ENDPOINT = "https://emulator:9297"


def _client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class FakeS3:
    """In-memory S3 with one bucket, its lifecycle rules and its objects."""

    def __init__(self, *, bucket_exists: bool, rules: list[dict[str, Any]], objects: set[str]):
        self.buckets: dict[str, dict[str, Any]] = {}
        if bucket_exists:
            self.buckets[BUCKET] = {"rules": copy.deepcopy(rules), "objects": set(objects)}

    def _bucket(self, name: str, operation: str) -> dict[str, Any]:
        if name not in self.buckets:
            raise _client_error("NoSuchBucket", operation)
        return self.buckets[name]

    def create_bucket(self, *, Bucket: str, **_: Any) -> dict[str, Any]:  # noqa: N803
        if Bucket in self.buckets:
            raise _client_error("BucketAlreadyOwnedByYou", "CreateBucket")
        self.buckets[Bucket] = {"rules": [], "objects": set()}
        return {}

    def put_bucket_lifecycle_configuration(
        self,
        *,
        Bucket: str,
        LifecycleConfiguration: dict[str, Any],  # noqa: N803
    ) -> dict[str, Any]:
        bucket = self._bucket(Bucket, "PutBucketLifecycleConfiguration")
        bucket["rules"] = copy.deepcopy(LifecycleConfiguration["Rules"])
        return {}

    def get_bucket_lifecycle_configuration(self, *, Bucket: str) -> dict[str, Any]:  # noqa: N803
        bucket = self._bucket(Bucket, "GetBucketLifecycleConfiguration")
        if not bucket["rules"]:
            raise _client_error("NoSuchLifecycleConfiguration", "GetBucketLifecycleConfiguration")
        return {"Rules": copy.deepcopy(bucket["rules"])}

    def put_object(self, *, Bucket: str, Key: str, **_: Any) -> dict[str, Any]:  # noqa: N803
        self._bucket(Bucket, "PutObject")["objects"].add(Key)
        return {}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        bucket = self._bucket(Bucket, "HeadObject")
        if Key not in bucket["objects"]:
            raise _client_error("404", "HeadObject")
        for rule in bucket["rules"]:
            prefix = (rule.get("Filter") or {}).get("Prefix", rule.get("Prefix"))
            if rule.get("Status") == "Enabled" and prefix is not None and Key.startswith(prefix):
                return {
                    "Expiration": f'expiry-date="Fri, 21 Dec 2029 00:00:00 GMT", '
                    f'rule-id="{rule["ID"]}"'
                }
        return {}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        self._bucket(Bucket, "DeleteObject")["objects"].discard(Key)
        return {}


_prefixes = st.sampled_from(["uploads/", "tmp/", "a/b/", "data-", "x"])
_old_rule = st.fixed_dictionaries(
    {
        "ID": st.sampled_from([svc.RULE_ID, "other-rule", "legacy"]),
        "Status": st.sampled_from(["Enabled", "Disabled"]),
        "Filter": _prefixes.map(lambda p: {"Prefix": p}),
        "Expiration": st.integers(min_value=1, max_value=3650).map(lambda d: {"Days": d}),
    }
)
_objects = st.sets(st.sampled_from(["uploads/a.wav", "uploads/b.png", "tmp/c", "x1", "keep"]))


# Feature: watermark-platform-modernisation, Property 40: Init_Service is idempotent
# **Validates: Requirements 18.11, 18.25**
@settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    bucket_exists=st.booleans(),
    old_rules=st.lists(_old_rule, max_size=3),
    objects=_objects,
    days=st.integers(min_value=1, max_value=3650),
    prefix=_prefixes,
    runs=st.integers(min_value=1, max_value=4),
)
def test_init_service_is_idempotent(
    bucket_exists: bool,
    old_rules: list[dict[str, Any]],
    objects: set[str],
    days: int,
    prefix: str,
    runs: int,
) -> None:
    fake = FakeS3(bucket_exists=bucket_exists, rules=old_rules, objects=objects)
    env = {
        "S3_INTERNAL_ENDPOINT": ENDPOINT,
        "S3_BUCKET": BUCKET,
        "LIFECYCLE_DAYS": str(days),
        "LIFECYCLE_PREFIX": prefix,
    }
    with (
        mock.patch.object(svc, "wait_for_emulator"),
        mock.patch.object(svc, "build_client", return_value=fake),
    ):
        for _ in range(runs):
            assert svc.main(env) == 0

    assert list(fake.buckets) == [BUCKET]
    state = fake.buckets[BUCKET]
    assert state["rules"] == [
        {
            "ID": svc.RULE_ID,
            "Status": "Enabled",
            "Filter": {"Prefix": prefix},
            "Expiration": {"Days": days},
        }
    ]
    assert state["objects"] == (set(objects) if bucket_exists else set())
