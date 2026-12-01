"""scripts/cover_art.py: a song file's cover art from its tags or the image beside it, as the batch runner sends it."""

import struct
from pathlib import Path

import pytest
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4, MP4Cover

from scripts.cover_art import MAX_COVER_BYTES, _embedded, find_art, image_type
from tests.batch_support import PNG, listed

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + bytes(20)
WEBP = b"RIFF\x1a\x00\x00\x00WEBPVP8 " + bytes(20)


def make_flac(path: Path, art: bytes | None = None) -> Path:
    """A FLAC file with only its metadata (enough for tag readers; there is no audio to play)."""
    rate, total = 44100, 44100
    packed = (rate << 44) | (1 << 41) | (15 << 36) | total
    info = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + packed.to_bytes(8, "big") + b"\x00" * 16
    path.write_bytes(b"fLaC" + bytes([0x80]) + len(info).to_bytes(3, "big") + info)
    audio = FLAC(path)
    audio["title"] = "Paper Lanterns"  # a real file has Vorbis comments
    if art:
        picture = Picture()
        picture.type = 3
        picture.mime = "image/png"
        picture.data = art
        audio.add_picture(picture)
    audio.save()
    return path


@pytest.mark.parametrize(("data", "kind"), [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")])
def test_an_image_is_known_by_its_first_bytes(data: bytes, kind: str) -> None:
    assert image_type(data) == kind


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"<svg onload=alert(1)>", b"RIFF\x00\x00\x00\x00WAVEfmt "])
def test_anything_else_is_not_an_image(data: bytes) -> None:
    assert image_type(data) is None


def test_a_flac_files_picture_is_its_cover(tmp_path: Path) -> None:
    assert find_art(make_flac(tmp_path / "a.flac", PNG)) == (PNG, "image/png")


def test_a_flac_file_with_tags_but_no_picture_has_no_embedded_cover(tmp_path: Path) -> None:
    assert find_art(make_flac(tmp_path / "a.flac")) is None


def test_an_m4a_files_cover_is_read_with_its_format() -> None:
    audio = MP4()
    audio.add_tags()
    assert audio.tags is not None
    audio.tags["covr"] = [MP4Cover(PNG, MP4Cover.FORMAT_PNG)]
    assert _embedded(audio) == (PNG, "image/png")
    audio.tags["covr"] = [MP4Cover(JPEG, MP4Cover.FORMAT_JPEG)]
    assert _embedded(audio) == (JPEG, "image/jpeg")
    del audio.tags["covr"]
    assert _embedded(audio) is None


def test_a_file_mutagen_cannot_read_still_has_the_folders_image(tmp_path: Path) -> None:
    song = tmp_path / "broken.mp3"
    song.write_bytes(b"not audio at all")
    (tmp_path / "cover.jpg").write_bytes(JPEG)
    assert find_art(song) == (JPEG, "image/jpeg")


def test_a_file_that_is_not_there_has_no_cover(tmp_path: Path) -> None:
    assert find_art(tmp_path / "missing" / "song.mp3") is None


def test_the_folders_first_cover_name_wins_and_other_images_do_not_count(tmp_path: Path) -> None:
    song = Path(listed(tmp_path).path)
    (tmp_path / "holiday.png").write_bytes(JPEG)
    assert find_art(song) is None
    (tmp_path / "front.png").write_bytes(WEBP)
    (tmp_path / "cover.png").write_bytes(PNG)
    assert find_art(song) == (PNG, "image/png")


def test_an_image_over_the_size_cap_is_not_sent(tmp_path: Path) -> None:
    song = Path(listed(tmp_path).path)
    (tmp_path / "cover.png").write_bytes(PNG + bytes(MAX_COVER_BYTES))
    assert find_art(song) is None
