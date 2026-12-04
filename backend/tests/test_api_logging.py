"""Unit tests for redacting JSON logging (Requirements 2.4, 2.5)."""

import io
import json
import logging

import pytest
from api import json_logging as api_logging
from hypothesis import given
from hypothesis import strategies as st

JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1MSJ9.c2lnbmF0dXJl"


@pytest.fixture
def lines():
    """Configure logging, yield a reader returning parsed JSON lines, then restore."""
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    stream = io.StringIO()
    api_logging.configure_logging("api", stream=stream)

    def read():
        out = stream.getvalue()
        return [json.loads(line) for line in out.splitlines() if line]

    yield read
    root.handlers[:] = saved
    root.setLevel(level)


def test_line_has_required_fields_and_context_ids(lines):
    t1 = api_logging.request_id_var.set("req-1")
    t2 = api_logging.job_id_var.set("job-9")
    try:
        logging.getLogger("x").info("hello %s", "world")
    finally:
        api_logging.request_id_var.reset(t1)
        api_logging.job_id_var.reset(t2)
    (rec,) = lines()
    assert rec["message"] == "hello world"
    assert rec["level"] == "INFO"
    assert rec["service"] == "api"
    assert rec["request_id"] == "req-1"
    assert rec["job_id"] == "job-9"
    assert rec["timestamp"]


def test_message_args_and_extra_are_redacted(lines):
    log = logging.getLogger("x")
    log.warning("auth Bearer abc.def-123 and jwt %s", JWT)
    log.warning("login failed password=hunter2 watermark_key: 'my secret key'")
    log.warning("payload %s", {"password": "p", "nested": {"Watermark_Key": "k"}, "ok": 1})
    log.warning("extra", extra={"watermark_key": "k1", "headers": f"Authorization: Bearer {JWT}"})
    recs = lines()
    dump = json.dumps(recs)
    for secret in ("abc.def-123", JWT, "hunter2", "my secret key", "'p'", "k1"):
        assert secret not in dump
    assert recs[2]["message"].count(api_logging.REDACTED) == 2
    assert "ok" in recs[2]["message"]
    assert recs[3]["watermark_key"] == api_logging.REDACTED


def test_exception_text_is_redacted(lines):
    try:
        raise ValueError(f"bad token {JWT}")
    except ValueError:
        logging.getLogger("x").exception("failed")
    (rec,) = lines()
    assert JWT not in rec["exception"]
    assert "ValueError" in rec["exception"]


def test_non_secret_text_is_unchanged():
    assert api_logging.redact_text("job 42 finished in 3 s") == "job 42 finished in 3 s"


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=6, max_size=30))
def test_secret_values_never_survive(secret):
    for name in ("password", "watermark_key", "access_token"):
        assert secret not in api_logging.redact_text(f"{name}={secret} done")
    assert secret not in api_logging.redact_text(f"Authorization: Bearer {secret}")
