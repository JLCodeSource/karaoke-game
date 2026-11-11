"""
Pytest configuration and shared fixtures for BasicPitch service tests.
"""

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def open_strings_wav(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthesised six-note test clip (shared/utils/synth_clip.py), rendered once per session."""
    from shared.utils.synth_clip import write_wav

    return write_wav(tmp_path_factory.mktemp("clip") / "guitar-open-strings.wav")


@pytest.fixture(scope="session")
def open_strings_midi(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The reference MIDI file for the clip above."""
    from shared.utils.synth_clip import write_reference_midi

    return write_reference_midi(tmp_path_factory.mktemp("ref") / "guitar-open-strings.mid")
