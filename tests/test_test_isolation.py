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


E2E_TESTS = sorted((ROOT / "tests" / "e2e").glob("*.py"))
PORT_DEFAULT = re.compile(r"getenv\(\s*\"E2E_[A-Z_]+\",\s*\"[^\"]*\b\d{4,5}\b")


@pytest.mark.parametrize("path", E2E_TESTS, ids=lambda p: p.name)
def test_the_e2e_tests_never_fall_back_to_the_live_stacks_ports(path: Path) -> None:
    """scripts/test-changed.sh hands the e2e tests their stack's ports (E2E_*); a default would reach the live stack."""
    assert offending(path, LOCAL_ADDRESS, PORT_DEFAULT) == []


def test_the_fresh_install_stack_takes_a_subnet_nothing_else_holds() -> None:
    fresh_install = (ROOT / "tests" / "e2e" / "test_fresh_install.py").read_text()
    assert "free_subnet(" in fresh_install
    assert "randbelow" not in fresh_install
