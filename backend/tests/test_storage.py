"""Unit tests for api.storage (Requirements 4.1, 4.2, 4.6, 4.8, 18.13, 18.14). No network."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from api.storage import ObjectInfo, Storage
from botocore.exceptions import ClientError
from botocore.stub import Stubber

CREDS = {"access_key_id": "AKIATESTKEY", "secret_access_key": "secret"}  # noqa: S106


def _make(**kw: object) -> Storage:
    return Storage("my-bucket", **CREDS, **kw)  # type: ignore[arg-type]


def test_presign_uses_public_endpoint_path_style_and_default_ttl() -> None:
    s = _make(internal_endpoint="https://emulator:4566", public_endpoint="https://192.0.2.5:4566")
    parts = urlsplit(s.presign_put("u/abc/a.wav"))
    assert parts.netloc == "192.0.2.5:4566"
    assert parts.path == "/my-bucket/u/abc/a.wav"
    assert parse_qs(parts.query)["X-Amz-Expires"] == ["900"]


def test_presign_get_custom_ttl() -> None:
    s = _make(public_endpoint="https://host.example:9000", ttl_seconds=60)
    q = parse_qs(urlsplit(s.presign_get("k")).query)
    assert q["X-Amz-Expires"] == ["60"]


def test_presign_without_endpoints_uses_regional_s3() -> None:
    s = _make(region="eu-west-1")
    parts = urlsplit(s.presign_get("k"))
    assert parts.netloc.endswith("amazonaws.com")
    assert "eu-west-1" in parse_qs(parts.query)["X-Amz-Credential"][0]


def test_internal_and_signing_clients_are_separate() -> None:
    s = _make(internal_endpoint="https://emulator:4566", public_endpoint="https://pub:4566")
    assert s._internal.meta.endpoint_url == "https://emulator:4566"  # noqa: SLF001
    assert s._signer.meta.endpoint_url == "https://pub:4566"  # noqa: SLF001


def test_head_returns_info_and_none_on_missing() -> None:
    s = _make(internal_endpoint="https://emulator:4566")
    with Stubber(s._internal) as stub:  # noqa: SLF001
        stub.add_response(
            "head_object",
            {"ContentLength": 7, "ContentType": "audio/wav", "ETag": '"e"'},
            {"Bucket": "my-bucket", "Key": "k"},
        )
        stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
        assert s.head("k") == ObjectInfo(size=7, content_type="audio/wav", etag='"e"')
        assert s.head("k") is None


def test_head_reraises_other_errors() -> None:
    s = _make()
    with Stubber(s._internal) as stub:  # noqa: SLF001
        stub.add_client_error("head_object", service_error_code="403", http_status_code=403)
        with pytest.raises(ClientError):
            s.head("k")


def test_delete_calls_internal_client() -> None:
    s = _make()
    with Stubber(s._internal) as stub:  # noqa: SLF001
        stub.add_response("delete_object", {}, {"Bucket": "my-bucket", "Key": "k"})
        s.delete("k")
        stub.assert_no_pending_responses()


def test_invalid_parameters_rejected() -> None:
    with pytest.raises(ValueError, match="bucket"):
        Storage("")
    with pytest.raises(ValueError, match="ttl"):
        Storage("b", ttl_seconds=0)
