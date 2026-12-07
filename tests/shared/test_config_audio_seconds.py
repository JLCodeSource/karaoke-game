"""Characterisation: the audio length cap shared by the API and the separator comes from MAX_AUDIO_SECONDS."""

import pytest

from shared import config


def test_the_audio_length_cap_is_half_an_hour_unless_the_environment_says_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_AUDIO_SECONDS", raising=False)
    assert config.max_audio_seconds() == config.DEFAULT_MAX_AUDIO_SECONDS == 30 * 60
    monkeypatch.setenv("MAX_AUDIO_SECONDS", "90")
    assert config.max_audio_seconds() == 90
