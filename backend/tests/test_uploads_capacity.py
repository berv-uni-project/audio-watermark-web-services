"""``/uploads``, ``/capacity`` and request validation (Req 4.1, 4.5, 7.2, 7.5, 7.7, 8.13, 9.5,
16.5, 16.11, 16.12)."""

import io
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest
from api.app import create_app
from api.schemas import EmbedRequest
from api.storage import ObjectInfo, Storage
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok
from watermark_core.formats import WavHandler
from watermark_core.profiles import get_profile
from watermark_core.types import AudioBuffer, SourceParams

CREDS = {"access_key_id": "AKIATESTKEY", "secret_access_key": "secret"}  # noqa: S106
SMALL_CAPS = {
    "MAX_AUDIO_BYTES": "1000",
    "MAX_IMAGE_BYTES": "200",
    "MAX_IMAGE_DIM": "64",
    "MAX_REFERENCE_IMAGE_BYTES": "2000",
}


class FakeStorage:
    """Serves one stored object and signs nothing."""

    ttl_seconds = 900

    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def head(self, key: str) -> ObjectInfo | None:
        data = self.objects.get(key)
        return None if data is None else ObjectInfo(len(data), None, None)

    def get(self, key: str, max_bytes: int) -> bytes:
        return self.objects[key][:max_bytes]


@pytest.fixture
def client_factory(monkeypatch: pytest.MonkeyPatch):
    def make(storage=None, **env: str) -> TestClient:  # noqa: ANN001
        from api.settings import load_settings  # noqa: PLC0415

        for name, value in {
            **ENV,
            "RATE_LIMIT_ANON_PER_MIN": "1000",
            "RATE_LIMIT_USER_PER_MIN": "1000",
            **env,
        }.items():
            monkeypatch.setenv(name, value)
        storage = storage or Storage("bucket", public_endpoint="https://pub.invalid:4566", **CREDS)
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
        )
        return TestClient(app)

    return make


def _wav(seconds: float, rate: int = 8000) -> bytes:
    samples = np.zeros((1, int(seconds * rate)))
    return WavHandler().encode(AudioBuffer(samples, rate, SourceParams(16, "PCM_16")))


# ---- /uploads ---------------------------------------------------------------------------


def test_upload_returns_presigned_put_under_user_prefix_with_ttl(client_factory) -> None:  # noqa: ANN001
    client = client_factory(PRESIGN_TTL_SECONDS="900")
    response = client.post(
        "/uploads",
        json={"kind": "audio", "size": 500, "content_type": "audio/wav"},
        headers=_auth("a|b/c"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["key"].startswith("uploads/user-a%7Cb%2Fc/") and body["key"].endswith(".wav")
    assert body["method"] == "PUT" and body["expires_in"] == 900
    assert body["headers"] == {"Content-Type": "audio/wav"}
    query = parse_qs(urlsplit(body["upload_url"]).query)
    assert query["X-Amz-Expires"] == ["900"]


def test_upload_ttl_comes_from_settings(client_factory) -> None:  # noqa: ANN001
    client = client_factory(PRESIGN_TTL_SECONDS="120")
    body = client.post("/uploads", json={"kind": "image", "size": 10}, headers=_auth()).json()
    assert body["expires_in"] == 120
    assert parse_qs(urlsplit(body["upload_url"]).query)["X-Amz-Expires"] == ["120"]


def test_upload_requires_token(client_factory) -> None:  # noqa: ANN001
    response = client_factory().post("/uploads", json={"kind": "audio", "size": 1})
    assert response.status_code == 401


def test_upload_audio_size_cap_is_413(client_factory) -> None:  # noqa: ANN001
    client = client_factory(**SMALL_CAPS)
    ok = client.post(
        "/uploads",
        json={"kind": "audio", "size": 1000, "content_type": "audio/wav"},
        headers=_auth(),
    )
    too_big = client.post(
        "/uploads",
        json={"kind": "audio", "size": 1001, "content_type": "audio/wav"},
        headers=_auth(),
    )
    assert ok.status_code == 200
    assert too_big.status_code == 413 and too_big.json()["code"] == "audio_too_large"


def test_upload_image_caps_are_413_and_reference_has_its_own_cap(client_factory) -> None:  # noqa: ANN001
    client = client_factory(**SMALL_CAPS)
    assert (
        client.post("/uploads", json={"kind": "image", "size": 201}, headers=_auth()).status_code
        == 413
    )
    reference = client.post(
        "/uploads", json={"kind": "reference_image", "size": 2000}, headers=_auth()
    )
    assert reference.status_code == 200
    assert reference.json()["key"].startswith("references/")
    assert (
        client.post(
            "/uploads", json={"kind": "reference_image", "size": 2001}, headers=_auth()
        ).status_code
        == 413
    )


@pytest.mark.parametrize(
    "extra",
    [{"content_type": "audio/mpeg"}, {"filename": "a.mp3"}, {}],
)
def test_upload_unsupported_audio_format_is_415_with_list(client_factory, extra) -> None:  # noqa: ANN001
    response = client_factory().post(
        "/uploads", json={"kind": "audio", "size": 10, **extra}, headers=_auth()
    )
    assert response.status_code == 415
    body = response.json()
    assert body["code"] == "unsupported_format"
    assert [f["name"] for f in body["supported_formats"]] == ["wav"]


def test_upload_audio_format_can_be_named_by_extension(client_factory) -> None:  # noqa: ANN001
    response = client_factory().post(
        "/uploads", json={"kind": "audio", "size": 10, "filename": "Song.WAV"}, headers=_auth()
    )
    assert response.status_code == 200
    assert response.json()["headers"]["Content-Type"] == "audio/wav"


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "video", "size": 1},
        {"kind": "audio", "size": 0},
        {"kind": "image", "size": 1, "content_type": "bad\r\nx"},
    ],
)
def test_upload_invalid_body_is_422(client_factory, body) -> None:  # noqa: ANN001
    response = client_factory().post("/uploads", json=body, headers=_auth())
    assert response.status_code == 422 and response.json()["code"] == "validation_error"


# ---- /capacity --------------------------------------------------------------------------


def test_capacity_for_duration_matches_core_estimator(client_factory) -> None:  # noqa: ANN001
    client = client_factory()
    body = {"audio_duration_s": 60, "payload": {"payload_type": "text", "byte_length": 20}}
    response = client.post("/capacity", json=body, headers=_auth())
    assert response.status_code == 200
    result = response.json()
    profile = get_profile("standard")
    assert result["capacity_bits"] == int(60 * profile.net_bit_rate)
    assert result["fits"] is True
    assert result["required_bits"] > 20 * 8
    short = client.post("/capacity", json={**body, "audio_duration_s": 0.5}, headers=_auth())
    assert short.json()["fits"] is False
    assert short.json()["min_duration_s"] == result["min_duration_s"] > 0.5


def test_capacity_image_and_reference_payloads(client_factory) -> None:  # noqa: ANN001
    client = client_factory()
    image = {"payload_type": "image", "width": 64, "height": 64, "image_mode": "1bit"}
    assert (
        client.post(
            "/capacity", json={"audio_duration_s": 100, "payload": image}, headers=_auth()
        ).json()["required_bits"]
        > 4096
    )
    reference = client.post(
        "/capacity",
        json={
            "audio_duration_s": 100,
            "profile": "robust",
            "payload": {"payload_type": "reference"},
        },
        headers=_auth(),
    )
    assert reference.status_code == 200 and reference.json()["profile"] == "robust"


def test_capacity_image_dimension_cap_is_422(client_factory) -> None:  # noqa: ANN001
    client = client_factory(**SMALL_CAPS)
    image = {"payload_type": "image", "width": 65, "height": 10, "image_mode": "gray8"}
    response = client.post(
        "/capacity", json={"audio_duration_s": 10, "payload": image}, headers=_auth()
    )
    assert response.status_code == 422
    assert response.json()["code"] == "image_dimensions_exceeded"
    image["width"] = 64
    assert (
        client.post(
            "/capacity", json={"audio_duration_s": 10, "payload": image}, headers=_auth()
        ).status_code
        == 200
    )


@pytest.mark.parametrize(
    "body",
    [
        {"payload": {"payload_type": "text", "byte_length": 0}, "audio_duration_s": 1},
        {"payload": {"payload_type": "text", "byte_length": 257}, "audio_duration_s": 1},
        {"payload": {"payload_type": "text", "byte_length": 5}},
        {
            "payload": {"payload_type": "text", "byte_length": 5},
            "audio_duration_s": 1,
            "audio_key": "k",
        },
        {"payload": {"payload_type": "image", "width": 5}, "audio_duration_s": 1},
        {"payload": {"payload_type": "audio"}, "audio_duration_s": 1},
        {"payload": {"payload_type": "reference"}, "audio_duration_s": 1, "profile": "nope"},
    ],
)
def test_capacity_invalid_requests_are_422(client_factory, body) -> None:  # noqa: ANN001
    response = client_factory().post("/capacity", json=body, headers=_auth())
    assert response.status_code == 422


def test_capacity_from_stored_audio_key(client_factory) -> None:  # noqa: ANN001
    key = "uploads/user-a/x.wav"
    storage = FakeStorage(
        {key: _wav(30), "uploads/user-b/x.wav": _wav(1), "uploads/user-a/bad": b"no"}
    )
    client = client_factory(storage)
    payload = {"payload_type": "text", "byte_length": 10}
    ok = client.post("/capacity", json={"audio_key": key, "payload": payload}, headers=_auth("a"))
    assert ok.status_code == 200 and ok.json()["duration_s"] == pytest.approx(30)
    assert ok.json()["fits"] is True
    other = client.post(
        "/capacity",
        json={"audio_key": "uploads/user-b/x.wav", "payload": payload},
        headers=_auth("a"),
    )
    assert other.status_code == 403
    missing = client.post(
        "/capacity",
        json={"audio_key": "uploads/user-a/none", "payload": payload},
        headers=_auth("a"),
    )
    assert missing.status_code == 404
    bad = client.post(
        "/capacity",
        json={"audio_key": "uploads/user-a/bad", "payload": payload},
        headers=_auth("a"),
    )
    assert bad.status_code == 415 and bad.json()["supported_formats"]


def test_capacity_stored_audio_over_cap_is_413(client_factory) -> None:  # noqa: ANN001
    key = "uploads/user-a/big.wav"
    client = client_factory(FakeStorage({key: _wav(1)}), MAX_AUDIO_BYTES="100")
    response = client.post(
        "/capacity",
        json={"audio_key": key, "payload": {"payload_type": "reference"}},
        headers=_auth("a"),
    )
    assert response.status_code == 413


# ---- EmbedRequest -----------------------------------------------------------------------


def _embed(**overrides: object) -> dict:
    return {
        "payload_type": "text",
        "audio_key": "uploads/u/a.wav",
        "watermark_key": "12345678",
        "text": "hello",
        **overrides,
    }


def test_embed_request_defaults_and_secret_key() -> None:
    request = EmbedRequest.model_validate(_embed())
    assert request.profile == "standard" and request.mode == "embedded"
    assert "12345678" not in repr(request) and "12345678" not in request.model_dump_json()


@pytest.mark.parametrize("text", ["", "x" * 257, "é" * 129, "\ud800"])
def test_embed_text_outside_1_to_256_utf8_bytes_is_rejected(text: str) -> None:
    with pytest.raises(ValidationError):
        EmbedRequest.model_validate(_embed(text=text))


@pytest.mark.parametrize("text", ["x", "x" * 256, "é" * 128, "日本語"])
def test_embed_text_within_limits_is_accepted(text: str) -> None:
    assert EmbedRequest.model_validate(_embed(text=text)).text == text


def test_embed_short_watermark_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EmbedRequest.model_validate(_embed(watermark_key="1234567"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"payload_type": "audio"},
        {"strength": 0.9},
        {"strength": 0.0},
        {"mode": "other"},
        {"text": None},
        {"payload_type": "image", "text": None},
        {"image_mode": "rgb"},
    ],
)
def test_embed_other_invalid_fields_are_rejected(overrides: dict) -> None:
    with pytest.raises(ValidationError):
        EmbedRequest.model_validate(_embed(**overrides))


def test_embed_image_payload_needs_image_key() -> None:
    body = _embed(payload_type="image", text=None, image_key="uploads/u/i.png", image_mode="gray8")
    assert EmbedRequest.model_validate(body).image_mode == "gray8"


def test_validation_error_body_does_not_echo_the_watermark_key(client_factory) -> None:  # noqa: ANN001
    app_client = client_factory()

    @app_client.app.post("/echo-check")  # type: ignore[attr-defined]
    async def echo(body: EmbedRequest) -> None:  # noqa: ARG001
        return None

    response = app_client.post("/echo-check", json=_embed(watermark_key="short"), headers=_auth())
    assert response.status_code == 422
    assert "short" not in response.text
    assert response.json()["errors"][0]["field"] == "watermark_key"
