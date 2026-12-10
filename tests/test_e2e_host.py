"""scripts/e2e_host.py: the host account the browser tests sign in as (a host needs an authenticator app and a grant)."""

import base64
from pathlib import Path

from tests.script_support import load_script

e2e_host = load_script("e2e_host")
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
# RFC 6238's SHA-1 test key, in base32 as an authenticator app is given it
RFC_KEY = base64.b32encode(b"12345678901234567890").decode()


def test_the_code_is_rfc_6238s_six_digits() -> None:
    """The app checks codes with pyotp's defaults: SHA-1, 30 s steps, 6 digits (the RFC's 8-digit codes, last six)."""
    assert e2e_host.totp(RFC_KEY, 59) == "287082"
    assert e2e_host.totp(RFC_KEY, 1111111109) == "081804"
    assert e2e_host.totp(RFC_KEY, 2000000000) == "279037"


def test_the_host_is_granted_with_the_apps_own_command_line() -> None:
    """Only the command line in the app container can make the first host (docs/security/hosts.md)."""
    compose = ["docker", "compose", "-p", "karaoke-ci-1"]
    assert e2e_host.grant_command(compose, "E2E Host") == [
        *compose, "exec", "-T", "karaoke-app", "/app/.venv/bin/python", "-m", "host_cli", "grant", "E2E Host",
    ]  # fmt: skip


def test_the_e2e_step_makes_the_host_before_the_browser_tests() -> None:
    script = (SCRIPTS / "test-changed.sh").read_text()
    step = script[script.index('section "e2e browsers') :]
    assert step.index("scripts/e2e_host.py") < step.index("browser_e2e")


def test_the_browser_tests_are_given_the_hosts_sign_in() -> None:
    lib = (SCRIPTS / "test-changed-lib.sh").read_text()
    runner = lib[lib.index("browser_e2e() {") :]
    for name in ("E2E_HOST_NAME", "E2E_HOST_PASSWORD", "E2E_HOST_TOTP"):
        assert f"-e {name}" in runner


def test_the_e2e_step_runs_the_sign_up_approval_spec_with_approval_on() -> None:
    """After the other specs (which need open sign-up), the app restarts in approval mode and its host is made admin."""
    script = (SCRIPTS / "test-changed.sh").read_text()
    step = script[script.index('section "e2e browsers, sign-up approval"') :]
    assert step.index("SIGN_UP=approval") < step.index("promote-admin") < step.index("approval.spec.mjs")
    assert script.index('section "e2e browsers (') < script.index('section "e2e browsers, sign-up approval"')
    spec = (SCRIPTS.parent / "frontend" / "e2e" / "specs" / "approval.spec.mjs").read_text()
    assert "E2E_SIGN_UP" in spec, "the main run, with open sign-up, must skip it"
