"""Test runs are isolated: nothing a test starts or reaches sits on a fixed host port, so several full checks run at once
on one machine, beside the live stack. A port comes from the OS (a server that binds port 0 itself) or from the band in
shared/testing/ports.py (a port handed to docker). A literal address that is only data (a QR code's text) carries the
marker `fixture address` on its line."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MARKER = "fixture address"
# passkeys.mjs and totp-qr.mjs are run by hand against a running game (GAME_URL); scripts/test-changed.sh runs the rest
BY_HAND = {"passkeys.mjs", "totp-qr.mjs"}
BROWSER_TESTS = sorted(p for p in (ROOT / "frontend" / "e2e").glob("*.mjs") if p.name not in BY_HAND)
FIXED_LISTEN = re.compile(r"\.listen\(\s*(?!0\b)[0-9A-Z_]+")
LOCAL_ADDRESS = re.compile(r"(localhost|127\.0\.0\.1):\$?\{?[0-9A-Z_]+")


def offending(path: Path, *patterns: re.Pattern[str]) -> list[str]:
    return [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if MARKER not in line and any(p.search(line) for p in patterns)
    ]


@pytest.mark.parametrize("path", BROWSER_TESTS, ids=lambda p: p.name)
def test_the_browser_tests_listen_on_a_port_the_os_picks(path: Path) -> None:
    assert offending(path, FIXED_LISTEN, LOCAL_ADDRESS) == []
