"""The one logger every service uses, which never writes secrets or personal data.

Every record passes ``RedactingFilter`` (message and traceback alike), so a call site that logs a URL, a header or an
exception cannot leak by accident. ``redact_uvicorn_logs`` covers uvicorn's own access log, which writes the whole request
URL (the phone WebSocket carries its token in the query).

What is removed: the value of anything named like a token, API key, secret, password, session, cookie or
``Authorization``; ``Bearer`` credentials; e-mail addresses; and the last part of an IPv4 address (``192.168.1.57``
becomes ``192.168.1.x``). What is kept: everything else, including the traceback itself.
"""

import logging
import re
import sys

SECRET_VALUE = re.compile(
    r"""(?P<name>\b[\w-]*(?:token|api[_-]?key|secret|password|passwd|session(?:id)?|authorization|cookie)[\w-]*)"""
    r"""(?P<sep>["']?\s*[:=]\s*["']?)(?:Bearer\s+)?[^\s&;,"'}]+""",
    re.IGNORECASE,
)
BEARER = re.compile(r"\bBearer\s+[\w.~+/=-]+", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IPV4 = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b")


def redact(text: str) -> str:
    """``text`` without secrets, e-mail addresses or whole IP addresses."""
    text = EMAIL.sub("[email]", text)
    text = SECRET_VALUE.sub(r"\g<name>\g<sep>[redacted]", text)
    text = BEARER.sub("Bearer [redacted]", text)
    return IPV4.sub(r"\1.x", text)


class RedactingFilter(logging.Filter):
    """Redacts a record's message and traceback in place, whichever handler writes it.

    ``keep_args`` leaves the record's arguments as a tuple, each text one redacted on its own, for a handler that unpacks
    them (uvicorn's access formatter does); otherwise the message is formatted first, so a secret split between the
    format string and its argument is caught too.
    """

    def __init__(self, *, keep_args: bool = False) -> None:
        super().__init__()
        self._keep_args = keep_args

    def filter(self, record: logging.LogRecord) -> bool:
        if self._keep_args and isinstance(record.args, tuple):
            record.args = tuple(redact(arg) if isinstance(arg, str) else arg for arg in record.args)
        else:
            record.msg = redact(record.getMessage())
            record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def redact_uvicorn_logs() -> None:
    """Make uvicorn's access and error logs redact too. Safe to call again."""
    for name, keep_args in (("uvicorn.access", True), ("uvicorn.error", False)):
        target = logging.getLogger(name)
        if not any(isinstance(existing, RedactingFilter) for existing in target.filters):
            target.addFilter(RedactingFilter(keep_args=keep_args))


logger = logging.getLogger("karaoke")
logger.setLevel(logging.INFO)
logger.propagate = False  # Prevent propagation to root logger to avoid duplication
logger.addFilter(RedactingFilter())

handler = logging.StreamHandler(sys.stdout)
formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(filename)s:%(lineno)d]: %(message)s")
handler.setFormatter(formatter)
logger.addHandler(handler)

# Usage: from shared.utils.logger import logger
