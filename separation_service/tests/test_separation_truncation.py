"""A source the decoder cannot read to the end is decoded tolerantly, and a stem that still comes out short fails."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import soundfile

from separation_engine import SeparationEngine, SeparationError
from shared.utils.audio_decode import LENGTH_TOLERANCE_SECONDS
from shared.utils.synth_clip import SAMPLE_RATE, write_damaged_mp3, write_wav
from stem_separator import StemSeparationError, StemSeparator

SECONDS = 40


def damaged_mp3(directory: Path) -> Path:
    return write_damaged_mp3(directory / "clip.mp3", SECONDS)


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


@pytest.mark.asyncio
async def test_a_short_stem_reaches_the_song_as_its_reason_and_nothing_is_stored(
    tmp_path: Path, test_bucket: str, vocal_bucket: str, accompaniment_bucket: str
) -> None:
    """The whole path on real MinIO: a damaged source is fetched, separated short and fails with the reason."""
    stems = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)
    stems.separator = SeparationEngine(model_dir=str(tmp_path))
    mp3 = damaged_mp3(tmp_path)
    await stems.minio_client.upload_file(test_bucket, "song.mp3", str(mp3))
    with (
        patch("separation_engine.Separator", side_effect=RecordingSeparator(7.4)),
        pytest.raises(StemSeparationError, match=r"could not be read past 0:07: the file may be damaged"),
    ):
        await stems.separate_audio("song", f"minio://{test_bucket}/song.mp3", "fast")
    assert await stems.minio_client.list_objects(vocal_bucket) == []
    assert await stems.minio_client.list_objects(accompaniment_bucket) == []
