"""A source the decoder cannot read to the end is decoded tolerantly, and a stem that still comes out short fails."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import soundfile
from test_audio_decode import SECONDS, damaged_mp3

from separation_engine import SeparationEngine, SeparationError
from shared.utils.audio_decode import LENGTH_TOLERANCE_SECONDS
from shared.utils.synth_clip import SAMPLE_RATE, write_wav


def tone(seconds: float) -> np.ndarray:
    return np.sin(np.linspace(0, 400, int(seconds * SAMPLE_RATE))).astype("float32")


class RecordingSeparator:
    """A Separator factory whose fakes write stems of ``stem_seconds`` and remember the file they were given."""

    def __init__(self, stem_seconds: float) -> None:
        self.stem_seconds = stem_seconds
        self.inputs: list[Path] = []
        self.input_seconds: list[float] = []

    def __call__(self, *_args: object, **kwargs: object) -> MagicMock:
        separator = MagicMock()
        separator.model_instance = MagicMock()
        separator.output_dir = Path(str(kwargs["output_dir"]))

        def separate(path: str, **_k: object) -> None:
            self.inputs.append(Path(path))
            self.input_seconds.append(soundfile.info(path).duration)
            for name in ("vocals", "accompaniment"):
                write_wav(Path(separator.output_dir) / f"{name}.mp3", tone(self.stem_seconds))  # WAV bytes, probed by content

        separator.separate.side_effect = separate
        return separator


@pytest.fixture(autouse=True)
def _quiet_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORCE_CPU_MODE", "true")
    monkeypatch.setattr("separation_engine.gpu_processes", lambda: None)


def test_the_separator_is_given_the_whole_song_decoded(tmp_path: Path) -> None:
    separator = RecordingSeparator(SECONDS)
    with patch("separation_engine.Separator", side_effect=separator):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(damaged_mp3(tmp_path)), str(tmp_path / "out"))
    assert separator.inputs[0].suffix == ".wav"
    assert separator.input_seconds[0] == pytest.approx(SECONDS, abs=LENGTH_TOLERANCE_SECONDS)


def test_a_stem_that_is_short_fails_the_separation_with_where_it_stopped(tmp_path: Path) -> None:
    with (
        patch("separation_engine.Separator", side_effect=RecordingSeparator(7.4)),
        pytest.raises(SeparationError, match=r"could not be read past 0:07: the file may be damaged"),
    ):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(damaged_mp3(tmp_path)), str(tmp_path / "out"))
