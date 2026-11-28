"""The tests must not depend on the developer's environment or the repo-root .env (which holds the live game's settings)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]

# Values a developer's .env or shell might hold that change what get_settings() returns.
AMBIENT = {
    "KARAOKE_HOST": "192.0.2.1",
    "KARAOKE_HTTPS": "1",
    "HTTPS_PORT": "9443",
    "MAX_UPLOAD_MB": "1",
    "CORS_ORIGINS": "https://elsewhere.example",
}


def test_a_test_run_ignores_the_ambient_settings() -> None:
    """Run a settings-sensitive test in a fresh pytest with the ambient values set: it must still pass."""
    env = {**os.environ, **AMBIENT}
    result = subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_phone.py", "tests/test_cors.py"],
        cwd=APP,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-2000:]


@pytest.mark.parametrize("name", sorted(AMBIENT))
def test_settings_start_from_their_defaults(name: str) -> None:
    assert name not in os.environ
