import json

import pytest
from pydantic import ValidationError

from shared.schemas.song_package import (
    LyricsError,
    SongManifest,
    StoredSong,
    audio_extension,
    normalize_lyrics,
    parse_lyrics,
)
from shared.separation_options import SEPARATION_OPTIONS, SeparationOption

SONG_ID = "3f6c1e0e-9a41-4b1c-8a60-2f4d8f0f3a11"


def test_manifest_requires_a_title_and_defaults_to_high_quality() -> None:
    manifest = SongManifest(title="  Test Tune  ")
    assert manifest.title == "Test Tune"
    assert manifest.quality == "high"
    with pytest.raises(ValidationError):
        SongManifest(title="")
    with pytest.raises(ValidationError):
        SongManifest()  # type: ignore[call-arg]


def test_manifest_rejects_unknown_fields() -> None:
    """Only documented descriptive fields are accepted, so nothing else is stored."""
    with pytest.raises(ValidationError):
        SongManifest(title="t", link="https://example.com/x")  # type: ignore[call-arg]


def test_manifest_limits() -> None:
    with pytest.raises(ValidationError):
        SongManifest(title="t", duration=0)
    with pytest.raises(ValidationError):
        SongManifest(title="t", quality="ultra")
    assert SongManifest(title="t", artist="a", language="en", duration=61.5, notes="own recording").duration == 61.5


def test_normalize_lyrics_accepts_a_list() -> None:
    items = normalize_lyrics([{"text": "la", "start": 2, "duration": 1}, {"text": "do", "start": 1}])
    assert [item.text for item in items] == ["do", "la"]  # sorted by start
    assert items[0].duration == 0.4  # default


def test_normalize_lyrics_accepts_the_wrapped_object_shape() -> None:
    """A wrapped document shape is {"lyrics": [...], "metadata": {...}}; it must come out as a plain list."""
    wrapped = {"song_id": "x", "lyrics": [{"text": "la", "start": 0, "duration": 1}], "metadata": {"language": "en"}}
    assert [item.model_dump() for item in normalize_lyrics(wrapped)] == [{"text": "la", "start": 0.0, "duration": 1.0}]


def test_normalize_lyrics_drops_blank_text_and_rejects_garbage() -> None:
    assert normalize_lyrics([{"text": "  ", "start": 0}]) == []
    for bad in ("nope", 3, {"lyrics": "nope"}, [1, 2], [{"text": "x", "start": -1}], [{"text": "x", "start": "soon"}]):
        with pytest.raises(LyricsError):
            normalize_lyrics(bad)


def test_parse_lyrics_reads_json_bytes() -> None:
    assert parse_lyrics(json.dumps([{"text": "la", "start": 0}]).encode())[0].text == "la"
    with pytest.raises(LyricsError, match="not valid JSON"):
        parse_lyrics(b"{not json")


def test_audio_extension() -> None:
    assert audio_extension("Song.MP3") == ".mp3"
    assert audio_extension("a.flac") == ".flac"
    assert audio_extension("a.exe") is None
    assert audio_extension(None) is None
    assert audio_extension("a.wav", (".mp3",)) is None


def test_stored_song_requires_a_uuid() -> None:
    manifest = SongManifest(title="t")
    ok = StoredSong(song_id=SONG_ID, audio_key=f"{SONG_ID}.mp3", created_at=1.0, manifest=manifest)
    assert ok.has_lyrics is False
    assert ok.active_option is None  # stems from before options were kept: the plain keys
    assert StoredSong(**{**ok.model_dump(), "active_option": "melband"}).active_option == "melband"
    with pytest.raises(ValidationError):
        StoredSong(song_id="../etc/passwd", audio_key="x", created_at=1.0, manifest=manifest)


@pytest.mark.parametrize("suffix", ["\n", "\r\n", " "])
def test_stored_song_refuses_an_id_with_anything_after_it(suffix: str) -> None:
    """``$`` matches before a trailing newline, so ``.match`` let ``uuid + "\\n"`` through into object keys."""
    with pytest.raises(ValidationError):
        StoredSong(song_id=SONG_ID + suffix, audio_key="x", created_at=1.0, manifest=SongManifest(title="t"))


@pytest.mark.parametrize("quality", ["fast", "high", "melband", "bsr368"])
def test_manifest_accepts_every_separation_quality(quality: str) -> None:
    assert SongManifest.model_validate({"title": "t", "quality": quality}).quality == quality


def test_manifest_accepts_an_option_added_to_the_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The choices come from the registry, not from a fixed list in the schema."""
    with pytest.raises(ValidationError):
        SongManifest(title="t", quality="newmodel")
    monkeypatch.setitem(
        SEPARATION_OPTIONS, "newmodel", SeparationOption("newmodel", "new.ckpt", overlap=2, half_precision="auto")
    )
    assert SongManifest(title="t", quality="newmodel").quality == "newmodel"
