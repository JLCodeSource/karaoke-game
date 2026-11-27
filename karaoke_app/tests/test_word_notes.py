"""Mapping timed lyric words to the melody notes they overlap, with synthesised words and notes."""

from models import MelodyNote
from shared.schemas.lyric_alignment import AlignedLine, TimedLyrics
from shared.schemas.song_package import LyricItem
from word_notes import map_words_to_notes


def lyrics_of(*lines: list[tuple[str, float, float]]) -> TimedLyrics:
    """Lines of (word, start, duration); each line spans its words."""
    built = []
    for words in lines:
        items = [LyricItem(text=t, start=s, duration=d) for t, s, d in words]
        start = items[0].start
        built.append(
            AlignedLine(
                text=" ".join(w.text for w in items),
                start=start,
                duration=items[-1].start + items[-1].duration - start,
                words=items,
            )
        )
    return TimedLyrics(lines=built)


def note(start: float, duration: float, pitch: int = 60) -> MelodyNote:
    return MelodyNote(pitch=pitch, start=start, duration=duration)


def test_each_word_gets_the_notes_it_overlaps() -> None:
    lyrics = lyrics_of([("la", 0.0, 1.0), ("li", 1.0, 1.0)])
    mapped = map_words_to_notes(lyrics, [note(0.0, 1.0), note(1.0, 1.0)])
    assert [(w.text, w.notes) for w in mapped] == [("la", [0]), ("li", [1])]


def test_a_word_over_several_notes_lists_them_in_time_order() -> None:
    lyrics = lyrics_of([("la", 0.0, 2.0)])
    mapped = map_words_to_notes(lyrics, [note(1.0, 0.5), note(0.0, 0.5), note(1.5, 0.5)])
    assert mapped[0].notes == [1, 0, 2]


def test_a_note_between_two_words_belongs_to_the_one_it_overlaps_most() -> None:
    lyrics = lyrics_of([("la", 0.0, 1.0), ("li", 1.0, 1.0)])
    # one long note, 0.7 s inside "la" and 0.3 s inside "li"
    mapped = map_words_to_notes(lyrics, [note(0.3, 1.0)])
    assert [w.notes for w in mapped] == [[0], []]


def test_a_word_with_no_note_under_it_has_none() -> None:
    lyrics = lyrics_of([("la", 0.0, 1.0), ("li", 5.0, 1.0)])
    assert [w.notes for w in map_words_to_notes(lyrics, [note(0.0, 1.0)])] == [[0], []]


def test_words_keep_their_line_and_timing() -> None:
    lyrics = lyrics_of([("la", 0.0, 1.0)], [("li", 2.0, 0.5)])
    mapped = map_words_to_notes(lyrics, [])
    assert [(w.text, w.line, w.start, w.duration) for w in mapped] == [("la", 0, 0.0, 1.0), ("li", 1, 2.0, 0.5)]


def test_a_word_over_one_note_is_one_syllable() -> None:
    mapped = map_words_to_notes(lyrics_of([("hello", 0.0, 1.0)]), [note(0.0, 1.0)])
    assert [(s.text, s.note) for s in mapped[0].syllables] == [("hello", 0)]


def test_a_word_over_several_notes_is_split_into_syllables_one_per_note() -> None:
    mapped = map_words_to_notes(lyrics_of([("hello", 0.0, 2.0)]), [note(0.0, 1.0), note(1.0, 1.0)])
    assert [(s.text, s.note) for s in mapped[0].syllables] == [("hel", 0), ("lo", 1)]


def test_extra_notes_beyond_the_syllables_hold_the_last_one() -> None:
    mapped = map_words_to_notes(lyrics_of([("la", 0.0, 3.0)]), [note(0.0, 1.0), note(1.0, 1.0), note(2.0, 1.0)])
    assert [(s.text, s.note) for s in mapped[0].syllables] == [("la", 0), ("", 1), ("", 2)]


def test_a_word_without_notes_has_no_syllables() -> None:
    assert map_words_to_notes(lyrics_of([("la", 0.0, 1.0)]), [])[0].syllables == []


def test_the_lyric_offset_shifts_the_words_before_they_meet_the_notes() -> None:
    lyrics = lyrics_of([("la", 0.0, 1.0), ("li", 1.0, 1.0)])
    mapped = map_words_to_notes(lyrics, [note(2.0, 1.0), note(3.0, 1.0)], offset=2.0)
    assert [(w.text, w.start, w.notes) for w in mapped] == [("la", 2.0, [0]), ("li", 3.0, [1])]
