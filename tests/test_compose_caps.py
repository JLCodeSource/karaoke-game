"""The upload and audio caps in `.env` reach the containers that enforce them (docs/security/uploads-and-paths.md)."""

import re

import pytest

from tests.compose_support import ROOT, module_constants, service_environment

# setting -> the constant in karaoke_app/settings.py that holds its default
APP_CAPS = {
    "MAX_UPLOAD_MB": "DEFAULT_MAX_UPLOAD_MB",
    "MAX_MANIFEST_BYTES": "DEFAULT_MAX_MANIFEST_BYTES",
    "MAX_LYRICS_BYTES": "DEFAULT_MAX_LYRICS_BYTES",
    "MAX_SIDECAR_BYTES": "DEFAULT_MAX_SIDECAR_BYTES",
    "MAX_COVER_BYTES": "DEFAULT_MAX_COVER_BYTES",
}
AUDIO_SECONDS = "MAX_AUDIO_SECONDS"
SETTINGS = ROOT / "karaoke_app" / "settings.py"
CONFIG = ROOT / "shared" / "config.py"


@pytest.mark.parametrize("name", [*APP_CAPS, AUDIO_SECONDS])
def test_an_override_in_env_reaches_the_app(name: str) -> None:
    assert service_environment("karaoke-app", **{name: "7"})[name] == "7"


def test_an_override_of_the_audio_length_reaches_the_separator_too() -> None:
    """Both refuse audio longer than the cap, and shared/config.py keeps them to one value."""
    assert service_environment("separation-service", **{AUDIO_SECONDS: "90"})[AUDIO_SECONDS] == "90"


@pytest.mark.parametrize("name", list(APP_CAPS))
def test_with_nothing_set_the_app_gets_the_code_default(name: str) -> None:
    default = module_constants(SETTINGS)[APP_CAPS[name]]
    assert service_environment("karaoke-app")[name] == str(default)


@pytest.mark.parametrize("service", ["karaoke-app", "separation-service"])
def test_with_nothing_set_the_audio_length_is_the_code_default(service: str) -> None:
    assert service_environment(service)[AUDIO_SECONDS] == str(module_constants(CONFIG)["DEFAULT_MAX_AUDIO_SECONDS"])


@pytest.mark.parametrize("name", [*APP_CAPS, AUDIO_SECONDS])
def test_env_example_documents_each_cap(name: str) -> None:
    assert re.search(rf"^#? ?{name}=", (ROOT / ".env.example").read_text(), re.MULTILINE)


def test_env_example_says_caddys_body_limit_goes_up_with_the_upload_caps() -> None:
    text = (ROOT / ".env.example").read_text()
    assert "ops/Caddyfile" in text
    assert "max_size" in text
