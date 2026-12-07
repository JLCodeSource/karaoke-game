"""A pytest plugin: the records the shared logger gets while a test runs, at every level (``logged``)."""

import logging
from collections.abc import Iterator

import pytest


@pytest.fixture
def logged() -> Iterator[list[logging.LogRecord]]:
    """The records the shared ``karaoke`` logger gets while a test runs, debug ones included."""
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("karaoke")
    handler = Collect()
    previous_level = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(previous_level)


def text_of(records: list[logging.LogRecord]) -> str:
    """Everything the records say, formatted, one per line."""
    return "\n".join(record.getMessage() for record in records)
