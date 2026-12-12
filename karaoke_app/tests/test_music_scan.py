"""Scanning a music folder: tags, embedded and sidecar lyrics, cover art, and staying inside the folder."""

import hashlib
from pathlib import Path

import pytest
from music_files import PNG, make_flac, make_wav

from music_scan import MusicScanner, OutsideFolderError, _small_file, inside


def test_tags_from_id3_with_synced_lyrics_and_art(tmp_path: Path) -> None:
    make_wav(
        tmp_path / "Invented Band" / "First Light" / "01 lanterns.wav",
        title="Paper Lanterns",
        artist="The Invented Band",
        album="First Light",
        synced_lyrics=[("paper lanterns", 1000), ("drifting", 2500)],
        art=PNG,
    )
    [found] = MusicScanner(tmp_path).scan()
    assert found.path == "Invented Band/First Light/01 lanterns.wav"
    assert (found.title, found.artist, found.album) == ("Paper Lanterns", "The Invented Band", "First Light")
    assert found.duration == pytest.approx(2.0, abs=0.05)
    assert (found.lyrics, found.lyrics_from) == ("synced", "embedded")
    assert found.art_from == "embedded"


def test_plain_embedded_lyrics_and_vorbis_comments(tmp_path: Path) -> None:
    make_wav(tmp_path / "a.wav", title="Quiet Orbit", plain_lyrics="round and round")
    make_flac(tmp_path / "b.flac", title="Glass Harbour", artist="Night Choir", lyrics="[00:01.00]glass\n[00:03.50]harbour")
    found = {f.path: f for f in MusicScanner(tmp_path).scan()}
    assert (found["a.wav"].lyrics, found["a.wav"].lyrics_from) == ("plain", "embedded")
    assert (found["b.flac"].title, found["b.flac"].artist) == ("Glass Harbour", "Night Choir")
    assert found["b.flac"].lyrics == "synced", "LRC-style timestamps in a lyrics comment count as synced"
    assert found["b.flac"].duration == pytest.approx(3.0, abs=0.01)


def test_sidecar_lrc_wins_and_folder_art_is_found(tmp_path: Path) -> None:
    make_wav(tmp_path / "album" / "song.wav", title="Paper Lanterns", plain_lyrics="untimed words")
    (tmp_path / "album" / "song.lrc").write_text("[00:01.00]paper\n[00:02.00]lanterns\n")
    (tmp_path / "album" / "Cover.JPG").write_bytes(b"\xff\xd8not really")
    [found] = MusicScanner(tmp_path).scan()
    assert (found.lyrics, found.lyrics_from) == ("synced", "lrc file")
    assert found.art_from == "folder"


def test_untagged_files_take_their_names_from_the_filename(tmp_path: Path) -> None:
    make_wav(tmp_path / "Night Choir - Quiet Orbit.wav")
    make_wav(tmp_path / "just_a_title.wav")
    found = {f.path: f for f in MusicScanner(tmp_path).scan()}
    assert (found["Night Choir - Quiet Orbit.wav"].artist, found["Night Choir - Quiet Orbit.wav"].title) == (
        "Night Choir",
        "Quiet Orbit",
    )
    assert (found["just_a_title.wav"].artist, found["just_a_title.wav"].title) == (None, "just a title")
    assert found["just_a_title.wav"].lyrics is None
    assert found["just_a_title.wav"].art_from is None


def test_other_files_hidden_folders_and_broken_audio_are_skipped(tmp_path: Path) -> None:
    make_wav(tmp_path / "good.wav")
    (tmp_path / "notes.txt").write_text("not music")
    make_wav(tmp_path / ".hidden" / "secret.wav")
    (tmp_path / "broken.flac").write_bytes(b"not a flac at all")
    assert [f.path for f in MusicScanner(tmp_path).scan()] == ["good.wav"]


def test_symlinks_out_of_the_folder_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    make_wav(outside / "elsewhere.wav")
    root = tmp_path / "music"
    make_wav(root / "here.wav")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    (root / "file-link.wav").symlink_to(outside / "elsewhere.wav")
    assert [f.path for f in MusicScanner(root).scan()] == ["here.wav"]


def test_results_are_sorted_and_cached_until_a_file_changes(tmp_path: Path) -> None:
    make_wav(tmp_path / "b.wav", title="B", artist="Zed")
    make_wav(tmp_path / "a.wav", title="A", artist="Amy")
    scanner = MusicScanner(tmp_path)
    assert [f.title for f in scanner.scan()] == ["A", "B"], "by artist, then album, then path"
    reads = scanner.reads
    scanner.scan()
    assert scanner.reads == reads, "unchanged files are not read again"
    make_wav(tmp_path / "a.wav", title="A2", artist="Amy", seconds=1.0)
    assert [f.title for f in scanner.scan()] == ["A2", "B"]


def test_cover_art_bytes_embedded_or_from_the_folder(tmp_path: Path) -> None:
    make_wav(tmp_path / "one" / "embedded.wav", art=PNG)
    make_flac(tmp_path / "two" / "flac.flac", art=PNG, title="x")
    make_wav(tmp_path / "three" / "plain.wav")
    (tmp_path / "three" / "folder.png").write_bytes(PNG)
    make_wav(tmp_path / "four" / "none.wav")
    scanner = MusicScanner(tmp_path)
    assert scanner.art("one/embedded.wav") == (PNG, "image/png")
    assert scanner.art("two/flac.flac") == (PNG, "image/png")
    assert scanner.art("three/plain.wav") == (PNG, "image/png")
    assert scanner.art("four/none.wav") is None


def empty_music_folder(tmp_path: Path) -> Path:
    """A folder of its own under ``tmp_path``, so a test can put files beside it, outside."""
    root = tmp_path / "music"
    root.mkdir()
    return root


@pytest.mark.parametrize("bad", ["../outside.wav", "/etc/passwd", "a/../../x.wav"])
def test_paths_must_stay_inside_the_folder(tmp_path: Path, bad: str) -> None:
    root = empty_music_folder(tmp_path)
    with pytest.raises(OutsideFolderError):
        inside(root, bad)
    with pytest.raises(OutsideFolderError):
        MusicScanner(root).art(bad)


@pytest.mark.parametrize("bad", ["../outside.wav", "absolute", "sub/../../outside.wav", "link.wav"])
def test_one_file_is_never_read_from_outside_the_folder(tmp_path: Path, bad: str) -> None:
    root = empty_music_folder(tmp_path)
    (root / "sub").mkdir()
    make_wav(tmp_path / "outside.wav", title="Silent Film")
    (root / "link.wav").symlink_to(tmp_path / "outside.wav")
    name = str(tmp_path / "outside.wav") if bad == "absolute" else bad
    scanner = MusicScanner(root)
    for read in (scanner.get, scanner.lyrics_text):
        with pytest.raises(OutsideFolderError):
            read(name)


def test_a_missing_folder_scans_as_empty(tmp_path: Path) -> None:
    assert MusicScanner(tmp_path / "not-there").scan() == []


def test_the_lyrics_text_of_a_file_is_the_sidecar_then_the_embedded_words(tmp_path: Path) -> None:
    make_wav(tmp_path / "sidecar.wav", title="Paper Lanterns", plain_lyrics="untimed words")
    (tmp_path / "sidecar.lrc").write_text("[00:01.00]paper\n[00:02.00]lanterns\n")
    make_wav(tmp_path / "plain.wav", title="Quiet Orbit", plain_lyrics="round and round")
    make_wav(tmp_path / "synced.wav", title="Glass Harbour", synced_lyrics=[("glass", 1000), ("harbour", 2500)])
    make_flac(tmp_path / "vorbis.flac", title="Night Choir", lyrics="[00:01.00]night\n[00:02.00]choir")
    make_wav(tmp_path / "none.wav", title="Silent Film")
    scanner = MusicScanner(tmp_path)
    assert scanner.lyrics_text("sidecar.wav") == "[00:01.00]paper\n[00:02.00]lanterns\n"
    assert scanner.lyrics_text("plain.wav") == "round and round"
    assert scanner.lyrics_text("synced.wav") == "[00:01.00]glass\n[00:02.50]harbour"
    assert scanner.lyrics_text("vorbis.flac") == "[00:01.00]night\n[00:02.00]choir"
    assert scanner.lyrics_text("none.wav") is None
    assert scanner.lyrics_text("missing.wav") is None


def test_the_lyrics_text_stays_inside_the_folder(tmp_path: Path) -> None:
    with pytest.raises(OutsideFolderError):
        MusicScanner(tmp_path).lyrics_text("../outside.wav")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_art_is_found_by_the_hash_of_the_audio_file(tmp_path: Path) -> None:
    with_art = make_wav(tmp_path / "a" / "lanterns.wav", title="Paper Lanterns", art=PNG)
    make_wav(tmp_path / "b" / "orbit.wav", title="Quiet Orbit", seconds=3.0)  # no art, and other bytes
    (tmp_path / "a" / "cover.png").write_bytes(PNG)
    scanner = MusicScanner(tmp_path)
    assert scanner.art_for_hashes({sha256_of(with_art)}) == (PNG, "image/png")
    assert scanner.art_for_hashes({sha256_of(tmp_path / "b" / "orbit.wav")}) is None  # the file has no art of its own
    assert scanner.art_for_hashes({"0" * 64}) is None  # no such file


def test_art_by_hash_uses_the_folder_image_and_accepts_any_of_the_hashes(tmp_path: Path) -> None:
    song = make_wav(tmp_path / "album" / "glass.wav", title="Glass Harbour")
    (tmp_path / "album" / "folder.png").write_bytes(PNG)
    assert MusicScanner(tmp_path).art_for_hashes({"1" * 64, sha256_of(song)}) == (PNG, "image/png")


def test_a_file_is_hashed_again_only_when_it_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    song = make_wav(tmp_path / "glass.wav", title="Glass Harbour", art=PNG)
    scanner = MusicScanner(tmp_path)
    digest = sha256_of(song)
    assert scanner.art_for_hashes({digest}) is not None
    monkeypatch.setattr(hashlib, "sha256", lambda *_: pytest.fail("hashed an unchanged file again"))
    assert scanner.art_for_hashes({digest}) is not None


def test_small_file_refuses_a_path_that_leaves_the_root(tmp_path: Path) -> None:
    """Characterisation: _small_file says no to a ``..`` path, an absolute path and a symlink out of the root."""
    root = tmp_path / "music"
    root.mkdir()
    (root / "inside.lrc").write_text("[00:01.00]words")
    outside = tmp_path / "outside.lrc"
    outside.write_text("[00:01.00]secret")
    (root / "link.lrc").symlink_to(outside)
    base = root.resolve()
    assert _small_file(root / "inside.lrc", 1000, base)
    assert not _small_file(root / ".." / "outside.lrc", 1000, base)
    assert not _small_file(outside, 1000, base)
    assert not _small_file(root / "link.lrc", 1000, base)
    assert not _small_file(root / "inside.lrc", 3, base), "over the cap"
    assert not _small_file(root / "missing.lrc", 1000, base)
