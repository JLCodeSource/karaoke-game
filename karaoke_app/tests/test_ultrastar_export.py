"""Writing a song as an UltraStar file, and reading it back with the importer. Invented words and tunes."""

from ultrastar import EXPORT_BPM, beat_seconds, export_ultrastar, parse_ultrastar

SONG = """#VERSION:1.0.0
#TITLE:Test Tune
#ARTIST:Nobody
#AUDIO:tune.wav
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
BEAT = beat_seconds(EXPORT_BPM)


def exported() -> str:
    song = parse_ultrastar(SONG.encode())
    return export_ultrastar(
        title="Test Tune", artist="Nobody", audio="tune.wav", cover="art.png", lyrics=song.word_lyrics(), notes=song.melody()
    )


def test_the_header_names_the_song_its_files_and_its_timing() -> None:
    header = exported().split("\n: ")[0].splitlines()
    assert header[:6] == [
        "#VERSION:1.0.0",
        "#TITLE:Test Tune",
        "#ARTIST:Nobody",
        "#AUDIO:tune.wav",
        "#COVER:art.png",
        "#BPM:300",
    ]
    assert header[6] == "#GAP:1000"


def test_the_importer_reads_back_the_same_words_timings_and_pitches() -> None:
    original = parse_ultrastar(SONG.encode())
    again = parse_ultrastar(exported().encode())
    assert [line.text for line in again.lyric_lines()] == [line.text for line in original.lyric_lines()]
    assert [w.text for line in again.word_lyrics().lines for w in line.words] == ["La", "la", "lay", "Hey", "ho"]
    assert [n.pitch for n in again.melody()] == [n.pitch for n in original.melody()]
    for new, old in zip(again.melody(), original.melody(), strict=True):
        assert abs(new.start - old.start) <= BEAT
        assert abs(new.duration - old.duration) <= BEAT
    assert [(n.golden, n.freestyle) for n in again.melody()] == [(n.golden, n.freestyle) for n in original.melody()]
