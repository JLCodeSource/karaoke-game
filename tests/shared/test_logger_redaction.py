"""The shared logger never writes tokens, keys, e-mail addresses or whole IP addresses, in a message or a traceback."""

import io
import logging
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from shared.utils.logger import RedactingFilter, logger, redact, redact_uvicorn_logs

SECRET = "s3cr3t-Value_abc123"  # noqa: S105 - a made-up value the log must not repeat


@contextmanager
def _capture(target: logging.Logger) -> Iterator[io.StringIO]:
    """What ``target`` writes through a plain handler, at INFO (an unconfigured logger inherits WARNING and drops it)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    previous_level = target.level
    target.setLevel(logging.INFO)
    target.addHandler(handler)
    try:
        yield stream
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)


@pytest.fixture
def written() -> Iterator[io.StringIO]:
    """What the shared logger writes, as its handlers would format it."""
    with _capture(logger) as stream:
        yield stream


@pytest.mark.parametrize(
    "line",
    [
        f"phone joined room?role=phone&token={SECRET}&x=1",
        f"player_token={SECRET}",
        f"headers: Authorization: Bearer {SECRET}",
        f"X-API-Key: {SECRET}",
        f'body {{"token": "{SECRET}", "name": "x"}}',
        f"Cookie: session={SECRET}; theme=dark",
        f"api_key='{SECRET}'",
        f"password={SECRET}",
    ],
)
def test_a_secret_in_a_message_is_not_written(written: io.StringIO, line: str) -> None:
    logger.info("saw %s", line)
    assert SECRET not in written.getvalue()
    assert "[redacted]" in written.getvalue()


def test_an_email_address_is_not_written(written: io.StringIO) -> None:
    logger.warning("sign-in for %s failed", "Jo.Singer+karaoke@example.co.uk")
    assert "example.co.uk" not in written.getvalue()
    assert "Jo.Singer" not in written.getvalue()
    assert "[email]" in written.getvalue()


def test_a_whole_ip_address_is_not_written(written: io.StringIO) -> None:
    logger.info("request from %s and %s", "192.168.1.57", "203.0.113.9:51234")
    text = written.getvalue()
    assert "192.168.1.57" not in text
    assert "203.0.113.9" not in text
    assert "192.168.1.x" in text
    assert "203.0.113.x" in text


def _upstream_refuses() -> None:
    message = f"upstream refused token={SECRET} for jo@example.com"
    raise RuntimeError(message)


def test_a_secret_in_a_traceback_is_not_written(written: io.StringIO) -> None:
    try:
        _upstream_refuses()
    except RuntimeError:
        logger.exception("lookup failed")
    assert SECRET not in written.getvalue()
    assert "jo@example.com" not in written.getvalue()
    assert "RuntimeError" in written.getvalue(), "the traceback itself is still there"


def test_an_ordinary_message_is_written_as_it_is(written: io.StringIO) -> None:
    logger.info("Uploaded %s for %s to %s", "vocals", "abc123", "stems/abc123.vocals.wav")
    assert "Uploaded vocals for abc123 to stems/abc123.vocals.wav" in written.getvalue()


def test_redact_cleans_a_plain_string() -> None:
    assert SECRET not in redact(f"?token={SECRET}")


def test_uvicorns_access_log_does_not_carry_the_phone_token() -> None:
    redact_uvicorn_logs()
    with _capture(logging.getLogger("uvicorn.access")) as stream:
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "198.51.100.7:4242",
            "GET",
            f"/api/v1/phone/rooms/ab/ws?role=phone&token={SECRET}",
            "1.1",
            101,
        )
    assert SECRET not in stream.getvalue()
    assert "198.51.100.7" not in stream.getvalue()
    assert "/api/v1/phone/rooms/ab/ws" in stream.getvalue()


def test_a_secret_in_a_stack_dump_is_not_written() -> None:
    record = logging.LogRecord("karaoke", logging.INFO, __file__, 1, "here", None, None)
    record.stack_info = f"Stack (most recent call last):\n  token={SECRET}"
    assert RedactingFilter().filter(record)
    assert SECRET not in (record.stack_info or "")


def test_redacting_uvicorns_logs_twice_adds_one_filter() -> None:
    redact_uvicorn_logs()
    redact_uvicorn_logs()
    for name in ("uvicorn.access", "uvicorn.error"):
        assert sum(isinstance(f, RedactingFilter) for f in logging.getLogger(name).filters) == 1
