"""Reading LRC, enhanced LRC, TTML and ASS/SSA lyric files into lines and word timings. Invented words, small fixtures."""

import pytest

from lyric_formats import MAX_LINES, LyricFormatError, ParsedLyrics, parse_lyrics_file

LRC = b"[ar:Nobody]\n[00:02.50]la la la\n[00:06.00]hey ho\n[00:09.00]\n"
ENHANCED = (
    b"[00:01.00]<00:01.00>Paper <00:01.50>lanterns <00:02.20>\n[00:03.00]plain line\n"
    b"[00:05.00]<00:05.00>Go<00:05.30>ing <00:05.60>home<00:06.40>\n"
)

TTML_WORD = b"""<?xml version="1.0" encoding="utf-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal"
 itunes:timing="Word">
<body><div>
<p begin="0:01.000" end="0:03.000"><span begin="0:01.000" end="0:01.500">Paper</span>
<span begin="0:01.500" end="0:02.500">lanterns</span></p>
<p begin="00:00:04.000" end="00:00:06.000"><span begin="00:00:04.000" end="00:00:04.400">Go</span>
<span begin="00:00:04.400" end="00:00:05.000">ing</span>
<span begin="00:00:05.000" end="00:00:06.000">home</span></p>
</div></body></tt>"""
TTML_LINE = b"""<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal"
 itunes:timing="Line">
<body><div><p begin="2.5s" end="6s">la la la</p><p begin="6000ms" end="9s">hey ho</p></div></body></tt>"""

ASS = b"""[Script Info]
Title: Invented
[V4+ Styles]
Format: Name, Fontname
Style: Default,Arial
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\an8\\k50}Paper {\\kf100}lan{\\ko50}terns
Comment: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,ignored
Dialogue: 0,0:00:04.00,0:00:06.00,Default,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}plain\\Nline, with comma
"""


def word_texts(parsed: ParsedLyrics) -> list[list[tuple[str, float, float]]]:
    return [[(w.text, round(w.start, 3), round(w.duration, 3)) for w in line.words] for line in parsed.word_lines]


def test_plain_lrc_gives_lines_and_no_word_timing() -> None:
    parsed = parse_lyrics_file("song.lrc", LRC)
    assert [(i.text, i.start, i.duration) for i in parsed.lines] == [("la la la", 2.5, 3.5), ("hey ho", 6.0, 3.0)]
    assert parsed.word_lines == ()


def test_enhanced_lrc_word_tags_time_the_words() -> None:
    parsed = parse_lyrics_file("song.lrc", ENHANCED)
    assert [i.text for i in parsed.lines] == ["Paper lanterns", "plain line", "Going home"]
    assert word_texts(parsed)[0] == [("Paper", 1.0, 0.5), ("lanterns", 1.5, 0.7)]
    assert word_texts(parsed)[2] == [("Going", 5.0, 0.6), ("home", 5.6, 0.8)]
    assert [w[0] for w in word_texts(parsed)[1]] == ["plain", "line"]  # an untagged line spreads its words over its time


def test_ttml_word_timing_joins_syllable_spans_into_words() -> None:
    parsed = parse_lyrics_file("song.ttml", TTML_WORD)
    assert [(i.text, i.start, i.duration) for i in parsed.lines] == [("Paper lanterns", 1.0, 2.0), ("Going home", 4.0, 2.0)]
    assert word_texts(parsed) == [
        [("Paper", 1.0, 0.5), ("lanterns", 1.5, 1.0)],
        [("Going", 4.0, 1.0), ("home", 5.0, 1.0)],
    ]


def test_ttml_line_timing_gives_lines_only() -> None:
    parsed = parse_lyrics_file("song.ttml", TTML_LINE)
    assert [(i.text, i.start, i.duration) for i in parsed.lines] == [("la la la", 2.5, 3.5), ("hey ho", 6.0, 3.0)]
    assert parsed.word_lines == ()


def test_ass_syllables_time_the_words_and_other_tags_are_stripped() -> None:
    parsed = parse_lyrics_file("song.ass", ASS)
    assert [(i.text, i.start, i.duration) for i in parsed.lines] == [
        ("Paper lanterns", 1.0, 2.0),
        ("plain line, with comma", 4.0, 2.0),
    ]
    assert word_texts(parsed)[0] == [("Paper", 1.0, 0.5), ("lanterns", 1.5, 1.5)]
    assert [w[0] for w in word_texts(parsed)[1]] == ["plain", "line,", "with", "comma"]


def test_the_format_is_found_from_the_content_when_the_name_is_wrong() -> None:
    assert [i.text for i in parse_lyrics_file("lyrics.txt", TTML_LINE).lines] == ["la la la", "hey ho"]
    assert next(i.text for i in parse_lyrics_file("lyrics.ssa", ASS).lines) == "Paper lanterns"
    assert [i.text for i in parse_lyrics_file(None, LRC).lines] == ["la la la", "hey ho"]


def test_utf8_bom_and_utf16_text_are_read() -> None:
    assert len(parse_lyrics_file("a.lrc", b"\xef\xbb\xbf" + LRC).lines) == 2
    assert len(parse_lyrics_file("a.lrc", LRC.decode().encode("utf-16")).lines) == 2


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("a.lrc", b"", "empty"),
        ("a.lrc", b"[ar:Nobody]\njust words\n", "no timed lines"),
        ("a.lrc", b"\xff\xfe\x00bad\x80\x81", "text"),
        ("a.lrc", b"[00:01.00]hi\x00there", "text"),
        ("a.lrc", b"[" + b"9" * 5000 + b":00.00]boom", "too long"),
        ("a.lrc", b"[99999999999:00.00]far away", "too late"),
        ("a.lrc", b"[00:" + b"9" * 400 + b"]inf", "too long"),
        ("a.ttml", b"<tt><body><div><p begin='1s'>x</p></div></body>", "XML"),
        ("a.ttml", b"<tt><body></body></tt>", "no timed lines"),
        (
            "a.ttml",
            b"<?xml version='1.0'?><!DOCTYPE tt [<!ENTITY a 'boom'>]><tt><body><p begin='1s' end='2s'>&a;</p></body></tt>",
            "XML",
        ),
        ("a.ttml", b'<tt><body><p begin="99999999999999s" end="1s">late</p></body></tt>', "too late"),
        ("a.ttml", b'<tt><body><p begin="banana" end="1s">x</p></body></tt>', "time"),
        ("a.ass", b"[Script Info]\nTitle: x\n", "[Events]"),
        ("a.ass", b"[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,x\n", "Format"),
        ("a.ass", b"[Events]\nFormat: Start, End, Text\nComment: 0:00:01.00,0:00:02.00,x\n", "no timed lines"),
        ("a.ass", b"[Events]\nFormat: Start, End, Text\nDialogue: 0:00:01.00,0:00:02.00,{\\k99999999999999}x\n", "too late"),
        ("a.bin", b"just some words\n", "format"),
    ],
)
def test_bad_files_are_refused_with_a_reason(name: str, data: bytes, reason: str) -> None:
    with pytest.raises(LyricFormatError) as err:
        parse_lyrics_file(name, data)
    assert reason.lower() in str(err.value).lower()


def test_a_file_with_too_many_lines_is_refused() -> None:
    data = b"".join(b"[00:%02d.00]x\n" % (i % 60) for i in range(MAX_LINES + 1))
    with pytest.raises(LyricFormatError, match="lines"):
        parse_lyrics_file("a.lrc", data)


def test_a_file_over_the_size_cap_is_refused() -> None:
    with pytest.raises(LyricFormatError, match="large"):
        parse_lyrics_file("a.lrc", b"[00:01.00]" + b"x" * (1024 * 1024))
