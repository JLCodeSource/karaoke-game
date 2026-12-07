"""What timing data a music file already has: sidecar files beside it, then its tags. Invented words and tunes."""

from pathlib import Path

from music_files import make_wav

from music_scan import MusicFile, MusicScanner

ULTRASTAR = "#TITLE:Paper Lanterns\n#ARTIST:Nobody\n#BPM:120\n#GAP:1000\n: 0 4 0 Pa\n: 4 4 2 per\n- 8\n: 12 4 4 lan\nE\n"
LRC = "[00:01.00]paper lanterns\n[00:03.00]drifting home\n"
ENHANCED = "[00:01.00]<00:01.00>Paper <00:01.50>lanterns <00:02.20>\n"
TTML = (
    '<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="1s" end="3s">'
    '<span begin="1s" end="1.5s">Paper</span><span begin="1.5s" end="2.5s"> lanterns</span></p></div></body></tt>'
)
ASS = (
    "[Script Info]\nTitle: x\n[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\k50}Paper {\\k100}lanterns\n"
)


def scanned(tmp_path: Path, **sidecars: str) -> MusicFile:
    """The one song in ``tmp_path`` after writing ``song.<ext>`` for each sidecar (extension -> text)."""
    make_wav(tmp_path / "song.wav", title="Paper Lanterns", seconds=2.0)
    for extension, text in sidecars.items():
        (tmp_path / f"song.{extension}").write_text(text)
    [found] = MusicScanner(tmp_path).scan()
    return found


def timing(file: MusicFile) -> tuple[str | None, str | None, bool, bool]:
    return file.lyrics, file.lyrics_from, file.has_word_timing, file.has_pitch


def test_a_file_with_nothing_beside_it_has_no_timing(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path)) == (None, None, False, False)


def test_an_ultrastar_sidecar_gives_word_timing_and_pitch(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, txt=ULTRASTAR)) == ("synced", "ultrastar file", True, True)


def test_a_txt_that_is_not_ultrastar_is_not_timing(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, txt="just some notes about the song\n")) == (None, None, False, False)


def test_a_plain_lrc_sidecar_times_lines_only(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, lrc=LRC)) == ("synced", "lrc file", False, False)


def test_an_enhanced_lrc_sidecar_times_words(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, lrc=ENHANCED)) == ("synced", "lrc file", True, False)


def test_ttml_and_ass_sidecars_time_words(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, ttml=TTML)) == ("synced", "ttml file", True, False)
    other = tmp_path / "other"
    other.mkdir()
    assert timing(scanned(other, ass=ASS)) == ("synced", "ass file", True, False)
    third = tmp_path / "third"
    third.mkdir()
    assert timing(scanned(third, ssa=ASS)) == ("synced", "ass file", True, False)


def test_a_sidecar_that_cannot_be_read_is_skipped_for_the_next(tmp_path: Path) -> None:
    assert timing(scanned(tmp_path, ttml="<tt><body>", lrc=LRC)) == ("synced", "lrc file", False, False)


def test_sidecars_beat_tags_and_ultrastar_beats_the_rest(tmp_path: Path) -> None:
    make_wav(tmp_path / "song.wav", title="Paper Lanterns", synced_lyrics=[("embedded", 1000)])
    assert timing(MusicScanner(tmp_path).scan()[0]) == ("synced", "embedded", False, False)
    (tmp_path / "song.ttml").write_text(TTML)
    assert timing(MusicScanner(tmp_path).scan()[0])[1] == "ttml file"
    (tmp_path / "song.txt").write_text(ULTRASTAR)
    assert timing(MusicScanner(tmp_path).scan()[0]) == ("synced", "ultrastar file", True, True)


def test_a_sidecar_that_links_out_of_the_folder_is_ignored(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text(ULTRASTAR)
    folder = tmp_path / "music"
    folder.mkdir()
    make_wav(folder / "song.wav", title="Paper Lanterns", seconds=2.0)
    (folder / "song.txt").symlink_to(outside)
    assert timing(MusicScanner(folder).scan()[0]) == (None, None, False, False)
