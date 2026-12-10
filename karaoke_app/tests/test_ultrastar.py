"""Reading UltraStar song files into lyric lines, word timing and notes. Invented words and tunes."""

import pytest

from ultrastar import UltraStarError, parse_ultrastar

# 120 BPM: a beat lasts 60000 / (120 * 4) = 125 ms. GAP 1000 ms moves everything one second later.
SONG = """#VERSION:1.0.0
#TITLE:Test Tune
#ARTIST:Nobody
#AUDIO:tune.mp3
#VIDEO:clip.mp4
#COVER:art.jpg
#LANGUAGE:English
#BPM:120
#GAP:1000
: 0 4 0 La
: 4 4 2  la
* 8 4 4  lay
- 12
: 16 4 -2 Hey
F 20 4 0  ho
E
"""


def sing(body: str, header: str = "#TITLE:T\n#BPM:120\n") -> str:
    return f"{header}{body}\nE\n"


def test_the_header_tags_are_read() -> None:
    song = parse_ultrastar(SONG.encode())
    assert (song.title, song.artist, song.audio, song.video, song.cover) == (
        "Test Tune",
        "Nobody",
        "tune.mp3",
        "clip.mp4",
        "art.jpg",
    )
    assert (song.language, song.version, song.bpm, song.gap) == ("English", "1.0.0", 120.0, 1000.0)
    assert (song.relative, song.duet) == (False, False)


def test_mp3_names_the_audio_in_a_0x_file_and_a_comma_is_a_decimal_point() -> None:
    song = parse_ultrastar(sing(": 0 4 0 a", "#TITLE:T\n#MP3:old.mp3\n#BPM:60,5\n").encode())
    assert (song.audio, song.bpm, song.version) == ("old.mp3", 60.5, None)


def test_a_beat_lasts_a_quarter_of_the_bpm_and_starts_after_the_gap() -> None:
    first, second, third, *_ = parse_ultrastar(SONG.encode()).notes
    assert (first.start, first.duration) == (1.0, 0.5)
    assert (second.start, third.start) == (1.5, 2.0)


def test_pitch_zero_is_c4_so_it_becomes_midi_60() -> None:
    assert [n.pitch for n in parse_ultrastar(SONG.encode()).notes] == [60, 62, 64, 58, 60]


def test_golden_freestyle_and_rap_notes_are_flags() -> None:
    body = ": 0 2 0 a\n* 2 2 0  b\nF 4 2 0  c\nR 6 2 0  d\nG 8 2 0  e"
    flags = [(n.golden, n.freestyle, n.rap) for n in parse_ultrastar(sing(body).encode()).notes]
    assert flags == [
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (False, False, True),
        (True, False, True),
    ]


def test_a_dash_breaks_the_line_and_a_space_starts_a_word() -> None:
    lines = parse_ultrastar(SONG.encode()).word_lyrics().lines
    assert [line.text for line in lines] == ["La la lay", "Hey ho"]
    assert [(w.text, w.start, w.duration) for w in lines[0].words] == [("La", 1.0, 0.5), ("la", 1.5, 0.5), ("lay", 2.0, 0.5)]
    assert (lines[0].start, lines[0].duration) == (1.0, 1.5)
    assert lines[1].start == 3.0


def test_syllables_without_a_space_make_one_word_and_a_tilde_holds_the_note() -> None:
    body = ": 0 2 0 Hel\n: 2 2 0 lo\n: 4 2 2 ~\n: 6 2 0  world"
    (line,) = parse_ultrastar(sing(body).encode()).word_lyrics().lines
    assert [(w.text, w.start, w.duration) for w in line.words] == [("Hello", 0.0, 0.75), ("world", 0.75, 0.25)]


def test_the_lyric_lines_are_the_text_of_each_line() -> None:
    lines = parse_ultrastar(SONG.encode()).lyric_lines()
    assert [(item.text, item.start, item.duration) for item in lines] == [("La la lay", 1.0, 1.5), ("Hey ho", 3.0, 1.0)]


def test_the_melody_carries_every_note_with_its_flags() -> None:
    melody = parse_ultrastar(SONG.encode()).melody()
    assert [(n.pitch, n.start, n.duration, n.golden, n.freestyle) for n in melody] == [
        (60, 1.0, 0.5, False, False),
        (62, 1.5, 0.5, False, False),
        (64, 2.0, 0.5, True, False),
        (58, 3.0, 0.5, False, False),
        (60, 3.5, 0.5, False, True),
    ]


def test_a_duet_keeps_both_parts() -> None:
    body = "P1\n: 0 4 0 One\n- 8\nP2\n: 4 4 5 Two\n- 12\nP1\n: 16 4 0 Again"
    song = parse_ultrastar(sing(body).encode())
    assert song.duet
    assert [(n.text, n.part) for n in song.notes] == [("One", 1), ("Two", 2), ("Again", 1)]
    assert [(item.text, item.start) for item in song.lyric_lines()] == [("One", 0.0), ("Two", 0.5), ("Again", 2.0)]
    assert [(n.part, n.pitch) for n in song.melody()] == [(1, 60), (2, 65), (1, 60)]


def test_a_solo_song_is_part_one() -> None:
    assert {n.part for n in parse_ultrastar(SONG.encode()).notes} == {1}


def test_relative_mode_adds_the_second_number_of_each_break_to_the_beats_after_it() -> None:
    body = ": 0 4 0 One\n: 4 4 0  two\n- 8 16\n: 0 4 0 Three\n- 8 16\n: 0 4 0 Four"
    song = parse_ultrastar(sing(body, "#TITLE:T\n#BPM:120\n#RELATIVE:YES\n").encode())
    assert song.relative
    assert [n.start for n in song.notes] == [0.0, 0.5, 2.0, 4.0]


def test_a_relative_break_without_a_second_number_moves_by_its_first() -> None:
    body = ": 0 4 0 One\n- 8\n: 0 4 0 Two"
    song = parse_ultrastar(sing(body, "#TITLE:T\n#BPM:120\n#RELATIVE:YES\n").encode())
    assert [n.start for n in song.notes] == [0.0, 1.0]


def test_nothing_after_the_end_line_is_read() -> None:
    song = parse_ultrastar(b"#TITLE:T\n#BPM:120\n: 0 4 0 a\nE\n: 4 4 0 b\n")
    assert len(song.notes) == 1


def test_a_missing_end_line_is_forgiven() -> None:
    assert len(parse_ultrastar(b"#TITLE:T\r\n#BPM:120\r\n: 0 4 0 a\r\n: 4 4 0 b\r\n").notes) == 2


def test_utf8_with_and_without_a_byte_order_mark() -> None:
    text = sing(": 0 4 0 Café", "#TITLE:Über\n#BPM:120\n")
    assert parse_ultrastar(text.encode()).title == "Über"
    with_mark = parse_ultrastar(b"\xef\xbb\xbf" + text.encode())
    assert (with_mark.title, with_mark.notes[0].text) == ("Über", "Café")


def test_cp1252_when_the_header_says_so() -> None:
    text = sing(": 0 4 0 Café", "#TITLE:Über\n#ENCODING:CP1252\n#BPM:120\n")
    song = parse_ultrastar(text.encode("cp1252"))
    assert (song.title, song.notes[0].text) == ("Über", "Café")


def test_a_file_that_is_not_utf8_and_names_no_encoding_is_read_as_cp1252() -> None:
    assert parse_ultrastar(sing(": 0 4 0 Café").encode("cp1252")).notes[0].text == "Café"


def test_an_encoding_name_that_is_not_known_is_not_looked_up() -> None:
    song = parse_ultrastar(sing(": 0 4 0 a", "#TITLE:T\n#ENCODING:../../etc/passwd\n#BPM:120\n").encode())
    assert len(song.notes) == 1


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00\x01\x02\xff\xfe" * 50,
        b"#TITLE:T\n#BPM:120\nE\n",  # no notes
        b"#TITLE:T\n: 0 4 0 a\nE\n",  # no BPM
        b"#TITLE:T\n#BPM:0\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:-120\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:nan\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:inf\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:99999999\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n#GAP:99999999999\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n#GAP:abc\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: x 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: 0 4\nE\n",
        b"#TITLE:T\n#BPM:120\n: 0 4 0 a b\n:\nE\n",  # a note line with no numbers
        b"#TITLE:T\n#BPM:120\n: -5 4 0 a\nE\n",  # starts before the audio
        b"#TITLE:T\n#BPM:120\n: 0 -4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: 0 4 500 a\nE\n",  # not a pitch a voice sings
        b"#TITLE:T\n#BPM:120\n: 0 4 -500 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: 99999999999999 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: 0 99999999999999999999 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\n: 0 4 0 a\x00b\nE\n",
        b"#TITLE:T\n#BPM:120\nP3\n: 0 4 0 a\nE\n",
        b"#TITLE:T\n#BPM:120\nZ 0 4 0 a\nE\n",
        b"<?xml version='1.0'?><ttml/>",
    ],
)
def test_malformed_and_hostile_files_are_refused_with_an_ultrastar_error(data: bytes) -> None:
    with pytest.raises(UltraStarError):
        parse_ultrastar(data)


def test_a_file_over_the_size_cap_is_refused_before_it_is_read() -> None:
    with pytest.raises(UltraStarError, match="larger"):
        parse_ultrastar(b"#" + b"x" * 200, max_bytes=100)


def test_more_notes_than_the_cap_are_refused() -> None:
    body = "\n".join(f": {i * 4} 4 0 a" for i in range(5))
    with pytest.raises(UltraStarError, match="notes"):
        parse_ultrastar(sing(body).encode(), max_notes=4)


def test_a_song_longer_than_four_hours_is_refused() -> None:
    with pytest.raises(UltraStarError, match="long"):
        parse_ultrastar(sing(": 6000000 4 0 a").encode())


def test_a_very_long_syllable_is_refused() -> None:
    with pytest.raises(UltraStarError, match="syllable"):
        parse_ultrastar(sing(": 0 4 0 " + "a" * 5000).encode())


def test_unknown_tags_and_stray_lines_are_ignored() -> None:
    song = parse_ultrastar(b"#TITLE:T\n#BPM:120\n#WHATEVER:x\n\njust words\n#NOCOLON\n: 0 4 0 a\nE\n")
    assert len(song.notes) == 1
