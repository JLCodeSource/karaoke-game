"""The lyric aligner, on a synthesised voice whose phrase times are known."""

import numpy as np
import pytest

from shared.utils.lyric_align import align_lines
from shared.utils.synth_clip import render_note

RATE = 16000
# (text, start, duration) of the phrases actually sung in the stem
SUNG = [("la la la", 2.0, 2.0), ("hey ho", 6.0, 1.5), ("fa la la la la", 10.0, 3.0), ("oh", 16.0, 1.0)]


def voice(phrases: list[tuple[str, float, float]], total: float = 20.0, noise: float = 0.002) -> np.ndarray:
    """Pitched phrases (a note per 0.5 s) on a quiet noise floor."""
    rng = np.random.default_rng(7)
    audio = rng.normal(0, noise, int(total * RATE))
    for _, start, duration in phrases:
        for k in range(int(duration / 0.5)):
            note = render_note(55 + (k % 4) * 2, seconds=0.5, rate=RATE, partials=6) * 0.5
            at = int((start + k * 0.5) * RATE)
            audio[at : at + len(note)] += note
    return audio.astype(np.float32)


def shifted(by: float, jitter: float = 0.0) -> list[tuple[str, float, float]]:
    return [(t, s + by + (jitter if i % 2 else 0.0), d) for i, (t, s, d) in enumerate(SUNG)]


@pytest.mark.parametrize("early", [-3.2, -1.0, 0.0, 1.7, 1.9])
def test_a_known_offset_is_found_and_corrected(early: float) -> None:
    result = align_lines(shifted(-early), voice(SUNG), RATE)  # lyrics are `early` seconds ahead of the voice
    assert result.offset == pytest.approx(early, abs=0.1)
    for line, (_, start, duration) in zip(result.lines, SUNG, strict=True):
        assert line.start == pytest.approx(start, abs=0.15)
        assert line.duration == pytest.approx(duration, abs=0.3)
    assert result.confidence > 0.9


def test_each_line_is_corrected_on_its_own_after_the_global_shift() -> None:
    result = align_lines(shifted(0.8, jitter=0.6), voice(SUNG), RATE)  # two lines further off than the rest
    for line, (_, start, _) in zip(result.lines, SUNG, strict=True):
        assert line.start == pytest.approx(start, abs=0.2)


def test_words_share_the_line_in_order_by_length() -> None:
    line = align_lines(shifted(0.0), voice(SUNG), RATE).lines[2]
    assert [w.text for w in line.words] == ["fa", "la", "la", "la", "la"]
    starts = [w.start for w in line.words]
    assert starts == sorted(starts)
    assert line.words[0].start == pytest.approx(line.start)
    last = line.words[-1]
    assert last.start + last.duration == pytest.approx(line.start + line.duration)


def test_lines_never_overlap() -> None:
    result = align_lines([(t, 2.0, 5.0) for t, _, _ in SUNG], voice(SUNG), RATE)
    ends = [line.start + line.duration for line in result.lines]
    assert all(line.start >= end - 1e-9 for line, end in zip(result.lines[1:], ends, strict=False))


def test_silence_leaves_the_lyrics_alone() -> None:
    quiet = np.zeros(10 * RATE, dtype=np.float32)
    result = align_lines([("la", 1.0, 1.0), ("ha", 3.0, 1.0)], quiet, RATE)
    assert (result.offset, result.confidence) == (0.0, 0.0)
    assert [round(line.start, 2) for line in result.lines] == [1.0, 3.0]
