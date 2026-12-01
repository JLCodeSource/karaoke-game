"""Ids the game makes itself (``uuid4().hex``): the one check every route and store applies before an id is used in a key."""

import re

HEX_ID = re.compile(r"[0-9a-f]{32}")


def is_hex_id(value: str) -> bool:
    """True for exactly 32 lower-case ASCII hex digits (``str.isalnum()`` also accepts digits of other scripts)."""
    return HEX_ID.fullmatch(value) is not None
