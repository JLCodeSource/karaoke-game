"""Reading LRCLIB's synced lyrics (LRC text) into timed lines. Invented words."""

from lookups import parse_lrc

LRC = """[ar:Nobody]
[ti:Test Tune]
[00:02.50] la la la
[00:06.00]hey ho
[00:01.00][00:09.25]chorus line
[00:12.00]
"""


def test_each_stamp_becomes_a_line_that_lasts_until_the_next() -> None:
    lines = parse_lrc(LRC)
    assert [(item.text, item.start, item.duration) for item in lines] == [
        ("chorus line", 1.0, 1.5),
        ("la la la", 2.5, 3.5),
        ("hey ho", 6.0, 3.25),
        ("chorus line", 9.25, 2.75),
    ]


def test_tags_and_text_without_stamps_give_nothing() -> None:
    assert parse_lrc("[ar:Nobody]\njust words\n") == ()


def test_the_last_line_gets_a_default_length() -> None:
    (only,) = parse_lrc("[00:03.00]solo")
    assert (only.start, only.duration) == (3.0, 4.0)
