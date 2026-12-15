"""Property test for rejection of unknown audio formats.

Feature: watermark-platform-modernisation, Property 18: Unknown formats are rejected with the
supported list

**Validates: Requirements 9.5**

For any byte content that matches no registered Audio_Format_Handler signature, the API returns
HTTP 415 and a body listing the currently supported formats. Content is checked through
``POST /capacity`` with a stored object. The declared type is checked through ``POST /uploads``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator

import pytest
from api.app import create_app
from api.settings import load_settings
from fastapi.testclient import TestClient
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok
from test_uploads_capacity import FakeStorage
from watermark_core.formats import FormatRegistry, WavHandler

_KEY = "uploads/user-a/unknown.bin"
_PAYLOAD = {"payload_type": "text", "byte_length": 10}
_REGISTRY = FormatRegistry()
_REGISTRY.register(WavHandler())
_EXPECTED = sorted(info.name for info in _REGISTRY.supported())


def _matches_no_handler(data: bytes) -> bool:
    try:
        _REGISTRY.detect(data)
    except Exception:  # noqa: BLE001  # any detection failure means "no handler"
        return True
    return False


@pytest.fixture(scope="module")
def storage() -> FakeStorage:
    return FakeStorage({})


@pytest.fixture(scope="module")
def client(storage: FakeStorage) -> Iterator[TestClient]:
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {
            **ENV,
            "RATE_LIMIT_ANON_PER_MIN": "1000000",
            "RATE_LIMIT_USER_PER_MIN": "1000000",
        }.items():
            patch.setenv(name, value)
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
        )
        yield TestClient(app)


def _assert_415_with_list(response) -> None:  # noqa: ANN001
    assert response.status_code == 415
    body = response.json()
    assert body["code"] == "unsupported_format"
    listed = sorted(item["name"] for item in body["supported_formats"])
    assert listed == _EXPECTED
    assert listed, "the list must not be empty"


@st.composite
def _unknown_content(draw: st.DrawFn) -> bytes:
    """Arbitrary bytes, including near-misses of the RIFF/WAVE signature, that no handler claims."""
    kind = draw(st.sampled_from(["random", "riff_not_wave", "wave_not_riff", "short"]))
    if kind == "random":
        data = draw(st.binary(min_size=0, max_size=256))
    elif kind == "riff_not_wave":
        data = b"RIFF" + draw(st.binary(min_size=4, max_size=4)) + draw(st.binary(max_size=64))
    elif kind == "wave_not_riff":
        data = draw(st.binary(min_size=4, max_size=4)) + draw(st.binary(min_size=4, max_size=4))
        data += b"WAVE" + draw(st.binary(max_size=64))
    else:
        data = (b"RIFF" + b"\x00" * 4 + b"WAVE")[: draw(st.integers(min_value=0, max_value=11))]
    assume(_matches_no_handler(data))
    return data


# Feature: watermark-platform-modernisation, Property 18: Unknown formats are rejected with the supported list  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(data=_unknown_content())
def test_unknown_stored_content_is_415_with_supported_list(
    client: TestClient, storage: FakeStorage, data: bytes
) -> None:
    storage.objects[_KEY] = data
    response = client.post(
        "/capacity", json={"audio_key": _KEY, "payload": _PAYLOAD}, headers=_auth("a")
    )
    _assert_415_with_list(response)


# Feature: watermark-platform-modernisation, Property 18: Unknown formats are rejected with the supported list  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(
    subtype=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789.+-", min_size=1, max_size=12),
    extension=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=6),
    declare=st.sampled_from(["mime", "extension"]),
)
def test_unknown_declared_type_is_415_with_supported_list(
    client: TestClient, subtype: str, extension: str, declare: str
) -> None:
    known = {mime for info in _REGISTRY.supported() for mime in info.mime_types}
    known_ext = {ext.lstrip(".") for info in _REGISTRY.supported() for ext in info.extensions}
    declared: dict[str, str]
    if declare == "mime":
        mime = f"audio/{subtype}"
        assume(mime not in known)
        declared = {"content_type": mime}
    else:
        assume(extension not in known_ext)
        declared = {"filename": f"clip.{extension}"}
    response = client.post(
        "/uploads", json={"kind": "audio", "size": 10, **declared}, headers=_auth("a")
    )
    _assert_415_with_list(response)
