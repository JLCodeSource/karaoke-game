"""The player build stage runs on a Node long-term-support line, pinned by digest (docs/security/dependencies.md)."""

import re

from tests.compose_support import ROOT

PLAYER_STAGE = re.compile(r"^FROM node:(?P<major>\d+)-slim@sha256:[0-9a-f]{64} AS player$", re.MULTILINE)


def test_the_player_is_built_on_a_node_lts_line_pinned_by_digest() -> None:
    """Node's odd-numbered majors are short-lived "current" lines with no long-term support."""
    found = PLAYER_STAGE.search((ROOT / "karaoke_app" / "Dockerfile").read_text())
    assert found, "the player stage must be `FROM node:<major>-slim@sha256:... AS player`"
    assert int(found["major"]) % 2 == 0
