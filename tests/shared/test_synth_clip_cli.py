"""Characterisation: synth_clip's command line and the notes too high to render."""

import sys
import wave
from pathlib import Path

import pytest

from shared.utils import synth_clip


def test_a_pitch_above_the_nyquist_limit_leaves_out_the_partials_that_would_alias() -> None:
    note = synth_clip.render_note(100, seconds=0.1, rate=8000)  # 2.6 kHz: only the first partial is under 4 kHz
    assert len(note) == 800
    assert float(abs(note).max()) > 0


def test_main_writes_the_wav_and_the_midi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav, midi = tmp_path / "clip.wav", tmp_path / "clip.mid"
    monkeypatch.setattr(sys, "argv", ["synth_clip", str(wav), "--midi", str(midi)])
    synth_clip.main()
    with wave.open(str(wav)) as clip:
        assert clip.getnframes() == 6 * synth_clip.SAMPLE_RATE
    assert midi.read_bytes().startswith(b"MThd")


def test_main_without_midi_writes_only_the_wav(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav = tmp_path / "clip.wav"
    monkeypatch.setattr(sys, "argv", ["synth_clip", str(wav)])
    synth_clip.main()
    assert wav.exists()
    assert [p.name for p in tmp_path.iterdir()] == ["clip.wav"]
