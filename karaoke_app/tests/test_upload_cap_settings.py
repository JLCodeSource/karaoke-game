"""The upload caps are settings: each reads its environment variable, and the default is what the app shipped with."""

import io
import json
from pathlib import Path

import pytest
from audio_fixtures import WAV, wav_declaring
from fastapi.testclient import TestClient
from music_files import PNG, make_wav

from music_scan import MusicScanner
from settings import get_settings

URL = "/api/v1/songs"
SMALL_CAP = 200  # bytes: far below every default, so a body this size shows the override is read


def post_song(client: TestClient, auth: dict[str, str], *, audio: bytes = WAV, **parts: bytes) -> int:
    files = {"manifest": ("manifest.json", json.dumps({"title": "Invented Tune"}).encode()), "audio": ("tune.wav", audio)}
    files |= {name: (f"{name}.json", data) for name, data in parts.items()}
    return client.post(URL, files={k: (v[0], io.BytesIO(v[1])) for k, v in files.items()}, headers=auth).status_code


def padded(document: object, size: int) -> bytes:
    body = json.dumps(document).encode()
    return body + b" " * (size - len(body))


def test_the_defaults_are_the_caps_the_app_shipped_with() -> None:
    settings = get_settings()
    assert settings.max_manifest_bytes == 64 * 1024
    assert settings.max_lyrics_bytes == 1024 * 1024
    assert settings.max_audio_seconds == 30 * 60
    assert settings.max_sidecar_bytes == 1024 * 1024
    assert settings.max_cover_bytes == 10 * 1024 * 1024


def test_max_manifest_bytes_sets_the_manifest_cap(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_MANIFEST_BYTES", str(SMALL_CAP))

    def post(size: int) -> int:
        files = {
            "manifest": ("m.json", io.BytesIO(padded({"title": "Invented Tune"}, size))),
            "audio": ("t.wav", io.BytesIO(WAV)),
        }
        return client.post(URL, files=files, headers=auth).status_code

    assert post(SMALL_CAP) == 201
    assert post(SMALL_CAP + 1) == 413


def test_max_lyrics_bytes_sets_the_lyrics_cap(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_LYRICS_BYTES", str(SMALL_CAP))
    lyrics = [{"text": "la", "start": 0, "duration": 1}]
    assert post_song(client, auth, lyrics=padded(lyrics, SMALL_CAP)) == 201
    assert post_song(client, auth, lyrics=padded(lyrics, SMALL_CAP + 1)) == 413


def test_max_audio_seconds_sets_the_declared_length_cap_of_an_upload(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_AUDIO_SECONDS", "60")
    assert post_song(client, auth, audio=wav_declaring(60)) == 201
    assert post_song(client, auth, audio=wav_declaring(61)) == 413


def test_max_sidecar_bytes_sets_the_lyrics_sidecar_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_SIDECAR_BYTES", str(SMALL_CAP))
    song = make_wav(tmp_path / "tune.wav", title="Invented Tune")
    line = "[00:01.00]la\n"
    sidecar = song.with_suffix(".lrc")
    sidecar.write_text(line + " " * (SMALL_CAP - len(line)))
    assert MusicScanner(tmp_path).scan()[0].lyrics_from == "lrc file"
    sidecar.write_text(line + " " * (SMALL_CAP + 1 - len(line)))
    assert MusicScanner(tmp_path).scan()[0].lyrics_from is None


def test_max_cover_bytes_sets_the_folder_cover_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_COVER_BYTES", str(SMALL_CAP))
    make_wav(tmp_path / "tune.wav", title="Invented Tune")
    cover = tmp_path / "cover.png"
    cover.write_bytes(PNG + bytes(SMALL_CAP - len(PNG)))
    assert MusicScanner(tmp_path).art("tune.wav") is not None
    cover.write_bytes(PNG + bytes(SMALL_CAP + 1 - len(PNG)))
    assert MusicScanner(tmp_path).art("tune.wav") is None
