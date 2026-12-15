"""Property test for the Watermark_Key minimum length (Requirement 8.13).

The test posts an ``EmbedRequest`` body to a route that uses the API's validation error handler,
so it checks the HTTP status a client sees. The Job route itself arrives in task 7.14.
"""

from __future__ import annotations

from api.errors import validation_error_handler
from api.schemas import MIN_KEY_LENGTH, EmbedRequest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

_app = FastAPI()
_app.add_exception_handler(RequestValidationError, validation_error_handler)


@_app.post("/probe")
def _probe(body: EmbedRequest) -> dict[str, bool]:
    return {"ok": body.watermark_key is not None}


_client = TestClient(_app)

# Any characters JSON can carry, so the length is the only thing that varies.
_KEYS = st.text(st.characters(blacklist_categories=("Cs",)), min_size=0, max_size=64)


def _body(key: str) -> dict[str, str]:
    return {
        "payload_type": "text",
        "text": "hello",
        "audio_key": "uploads/audio/a.wav",
        "watermark_key": key,
    }


# Feature: watermark-platform-modernisation, Property 16: Watermark_Key minimum length is enforced
# **Validates: Requirements 8.13**
@settings(max_examples=200, deadline=None)
@given(key=_KEYS)
def test_watermark_key_rejected_with_422_iff_shorter_than_minimum(key: str) -> None:
    response = _client.post("/probe", json=_body(key))

    if len(key) < MIN_KEY_LENGTH:
        assert response.status_code == 422
        assert any(err["field"] == "watermark_key" for err in response.json()["errors"])
    else:
        assert response.status_code == 200
