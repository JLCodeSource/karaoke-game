import wave
from pathlib import Path

import numpy as np

from shared.utils.synth_clip import (
    NOTE_SECONDS,
    OPEN_STRINGS,
    SAMPLE_RATE,
    midi_to_hz,
    render_clip,
    write_reference_midi,
    write_wav,
)


def test_clip_has_six_one_second_notes() -> None:
    clip = render_clip()
    assert len(clip) == int(len(OPEN_STRINGS) * NOTE_SECONDS * SAMPLE_RATE)
    assert clip.dtype == np.float32
    assert np.max(np.abs(clip)) <= 0.8 + 1e-6


def test_each_second_has_the_expected_fundamental() -> None:
    clip = render_clip()
    n = int(NOTE_SECONDS * SAMPLE_RATE)
    for i, pitch in enumerate(OPEN_STRINGS):
        window = clip[i * n + n // 10 : i * n + n // 2]  # skip the attack
        spectrum = np.abs(np.fft.rfft(window * np.hanning(len(window))))
        peak_hz = np.argmax(spectrum) * SAMPLE_RATE / len(window)
        assert abs(peak_hz - midi_to_hz(pitch)) < 3.0, (pitch, peak_hz)


def test_output_is_deterministic(tmp_path: Path) -> None:
    first = write_wav(tmp_path / "a.wav").read_bytes()
    second = write_wav(tmp_path / "b.wav").read_bytes()
    assert first == second


def test_wav_is_mono_16_bit(tmp_path: Path) -> None:
    with wave.open(str(write_wav(tmp_path / "c.wav"))) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, SAMPLE_RATE)
        assert wav.getnframes() == len(OPEN_STRINGS) * SAMPLE_RATE


def test_reference_midi_lists_the_same_pitches(tmp_path: Path) -> None:
    import mido

    midi = mido.MidiFile(str(write_reference_midi(tmp_path / "ref.mid")))
    notes = [m.note for m in midi.tracks[0] if m.type == "note_on"]
    assert notes == list(OPEN_STRINGS)
    assert abs(midi.length - len(OPEN_STRINGS) * NOTE_SECONDS) < 0.01
