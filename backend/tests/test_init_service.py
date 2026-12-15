"""Unit tests for the Init_Service steps (Requirements 4.9, 18.11, 18.25)."""

from __future__ import annotations

import boto3
import pytest
from botocore.config import Config
from botocore.stub import Stubber
from emulator.init import init_service as svc

BUCKET = "test-bucket"
ENV = {"S3_INTERNAL_ENDPOINT": "https://emulator:9297", "S3_BUCKET": BUCKET}


def _config(**overrides: object) -> svc.InitConfig:
    return svc.InitConfig(endpoint="https://emulator:9297", bucket=BUCKET, **overrides)  # type: ignore[arg-type]


@pytest.fixture(name="s3")
def _s3():
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        endpoint_url="https://emulator:9297",
        aws_access_key_id="unit",  # noqa: S106 - stubbed client, never sent
        aws_secret_access_key="unit",  # noqa: S106
        config=Config(s3={"addressing_style": "path"}),
    )
    with Stubber(client) as stubber:
        yield client, stubber


def _rule(days: int = 30, prefix: str = "uploads/") -> dict:
    return {
        "Rules": [
            {
                "ID": svc.RULE_ID,
                "Status": "Enabled",
                "Filter": {"Prefix": prefix},
                "Expiration": {"Days": days},
            }
        ]
    }


def test_config_requires_endpoint_and_bucket() -> None:
    with pytest.raises(svc.InitError) as err:
        svc.InitConfig.from_env({})
    assert err.value.step == "config"


def test_config_reads_defaults_and_rejects_bad_days() -> None:
    config = svc.InitConfig.from_env(ENV)
    assert (config.days, config.prefix) == (30, "uploads/")
    with pytest.raises(svc.InitError):
        svc.InitConfig.from_env({**ENV, "LIFECYCLE_DAYS": "0"})


def test_create_bucket_accepts_existing_bucket(s3) -> None:
    client, stubber = s3
    stubber.add_client_error("create_bucket", service_error_code="BucketAlreadyOwnedByYou")
    svc.create_bucket(client, _config())
    stubber.assert_no_pending_responses()


def test_create_bucket_names_step_on_other_errors(s3) -> None:
    client, stubber = s3
    stubber.add_client_error("create_bucket", service_error_code="InternalError")
    with pytest.raises(svc.InitError) as err:
        svc.create_bucket(client, _config())
    assert err.value.step == "create-bucket"


def test_put_lifecycle_sends_one_rule_with_days_and_prefix(s3) -> None:
    client, stubber = s3
    stubber.add_response(
        "put_bucket_lifecycle_configuration",
        {},
        {"Bucket": BUCKET, "LifecycleConfiguration": _rule()},
    )
    svc.put_lifecycle(client, _config())
    stubber.assert_no_pending_responses()


def test_read_back_accepts_matching_rule(s3) -> None:
    client, stubber = s3
    stubber.add_response("get_bucket_lifecycle_configuration", _rule(), {"Bucket": BUCKET})
    svc.read_back_lifecycle(client, _config())


def test_read_back_rejects_changed_days(s3) -> None:
    client, stubber = s3
    stubber.add_response("get_bucket_lifecycle_configuration", _rule(days=7), {"Bucket": BUCKET})
    with pytest.raises(svc.InitError) as err:
        svc.read_back_lifecycle(client, _config())
    assert err.value.step == "read-back"


def test_probe_requires_expiration_header_and_cleans_up(s3) -> None:
    client, stubber = s3
    stubber.add_response("put_object", {})
    stubber.add_response("head_object", {})
    stubber.add_response("delete_object", {})
    with pytest.raises(svc.InitError) as err:
        svc.probe_expiration(client, _config())
    assert err.value.step == "probe"
    stubber.assert_no_pending_responses()


def test_probe_returns_key_when_expiration_is_stamped(s3) -> None:
    client, stubber = s3
    stubber.add_response("put_object", {})
    stubber.add_response(
        "head_object",
        {"Expiration": 'expiry-date="Fri, 21 Dec 2029 00:00:00 GMT", rule-id="expire-objects"'},
    )
    key = svc.probe_expiration(client, _config())
    assert key.startswith("uploads/init-probe-")


def test_main_names_failed_step(capsys: pytest.CaptureFixture[str]) -> None:
    assert svc.main({}) == 1
    assert "step 'config'" in capsys.readouterr().err
    env = {**ENV, "S3_INTERNAL_ENDPOINT": "https://127.0.0.1:1", "INIT_WAIT_TIMEOUT_SECONDS": "0"}
    assert svc.main(env) == 1
    assert "step 'wait'" in capsys.readouterr().err
