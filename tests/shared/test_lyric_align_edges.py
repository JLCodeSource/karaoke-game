"""Characterisation: the lyric aligner's edges (nothing to hear, nothing to spread)."""

import numpy as np

from shared.utils.lyric_align import HOP, _bridge, _spread, activity, global_offset


def test_activity_of_less_than_one_frame_is_empty() -> None:
    assert len(activity(np.zeros(3, dtype=np.float32), 16000)) == 0


def test_activity_of_a_constant_tone_is_silent() -> None:
    assert not activity(np.full(32000, 0.3, dtype=np.float32), 16000).any()


def test_spread_of_blank_text_has_no_words() -> None:
    assert _spread("   ", 0.0, 1.0) == ()


def test_spread_shares_the_time_by_letters() -> None:
    words = _spread("ab cdef", 0.0, 6.0)
    assert [(w.text, round(w.start, 3), round(w.duration, 3)) for w in words] == [("ab", 0.0, 2.0), ("cdef", 2.0, 4.0)]


def test_global_offset_of_no_lines_is_zero() -> None:
    assert global_offset([], np.zeros(10)) == 0.0


def test_bridge_fills_a_short_silence_but_not_a_long_one() -> None:
    mask = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1], dtype=float)
    bridged = _bridge(mask, gap=3 * HOP)
    assert bridged.tolist() == [1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 1]
