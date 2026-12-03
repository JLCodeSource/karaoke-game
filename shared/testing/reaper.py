"""Stub: removes the test servers a run left behind."""

from datetime import timedelta

MAX_AGE = timedelta(hours=12)


def reap(max_age: timedelta = MAX_AGE) -> list[str]:
    del max_age
    return []


def main(argv: list[str] | None = None) -> int:
    del argv
    return 0
