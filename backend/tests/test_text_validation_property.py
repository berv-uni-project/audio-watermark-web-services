"""Property test for text Payload length and encoding validation (Req 7.2, 7.7)."""
# ruff sorts ``api`` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order,missing-function-docstring

import json

from api.schemas import EmbedRequest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

_BASE = {
    "payload_type": "text",
    "audio_key": "uploads/u/a.wav",
    "watermark_key": "12345678",
}

# Mixes ASCII and multi-byte characters so the byte length differs from the character length.
# Lone surrogates are included: they cannot be encoded as UTF-8.
_TEXT = st.text(
    alphabet=st.one_of(
        st.characters(codec="ascii"),
        st.characters(min_codepoint=0x80, max_codepoint=0x10FFFF, exclude_categories=()),
    ),
    min_size=0,
    max_size=300,
)
# Sizes that straddle the 1 and 256 byte limits.
_BOUNDARY = st.builds(
    lambda unit, count: unit * count,
    st.sampled_from(["a", "é", "日", "😀"]),
    st.integers(min_value=0, max_value=140),
)


def _is_valid(text: str) -> bool:
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    return 1 <= size <= 256


def _accepted(text: str) -> bool:
    try:
        EmbedRequest.model_validate({**_BASE, "text": text})
    except ValidationError:
        return False
    return True


# Feature: watermark-platform-modernisation, Property 9: Text payload length and encoding
# validation
# **Validates: Requirements 7.2, 7.7**
@settings(max_examples=200, deadline=None)
@given(text=st.one_of(_TEXT, _BOUNDARY))
def test_text_is_accepted_iff_valid_utf8_of_1_to_256_bytes(text: str) -> None:
    assert _accepted(text) == _is_valid(text)


# Feature: watermark-platform-modernisation, Property 9: Text payload length and encoding
# validation
# **Validates: Requirements 7.2, 7.7**
@settings(max_examples=100, deadline=None)
@given(raw=st.binary(min_size=0, max_size=300))
def test_json_body_text_bytes_accepted_iff_valid_utf8_of_1_to_256_bytes(raw: bytes) -> None:
    prefix = json.dumps({**_BASE, "text": ""}).rsplit('""', 1)[0].encode()
    body = prefix + b'"' + raw.replace(b"\\", b"/").replace(b'"', b"'") + b'"}'
    try:
        decoded = raw.replace(b"\\", b"/").replace(b'"', b"'").decode("utf-8")
    except UnicodeDecodeError:
        decoded = None
    try:
        parsed = EmbedRequest.model_validate_json(body)
    except ValidationError:
        parsed = None
    if decoded is None:
        assert parsed is None
    else:
        # Control characters are invalid inside a JSON string, so they are rejected as well.
        has_control = any(ord(ch) < 0x20 for ch in decoded)
        expected = _is_valid(decoded) and not has_control
        assert (parsed is not None) == expected


# Feature: watermark-platform-modernisation, Property 38: Unsupported Payload type is rejected
# **Validates: Requirements 7.8**
@settings(max_examples=100, deadline=None)
@given(kind=st.text(max_size=20).filter(lambda s: s not in {"image", "text", "reference"}))
def test_unknown_payload_type_is_rejected_by_the_enum(kind: str) -> None:
    try:
        EmbedRequest.model_validate({**_BASE, "payload_type": kind, "text": "hi"})
    except ValidationError as error:
        assert error.errors()[0]["loc"] == ("payload_type",)
    else:
        raise AssertionError("unknown payload_type was accepted")
