"""Hostile uploads and file names: content that lies about its type, size caps and paths that try to leave their root.

See docs/security/uploads-and-paths.md for the entry points and what each one enforces.
"""

import io
import json

import pytest
from audio_fixtures import MP3, WAV
from fakes import FakePublisher, FakeStorage
from fastapi.testclient import TestClient

URL = "/api/v1/songs"
Upload = tuple[str, io.BytesIO]


def package(audio: tuple[str, bytes], **extra: tuple[str, bytes]) -> dict[str, Upload]:
    parts = {"manifest": ("manifest.json", json.dumps({"title": "Invented Tune"}).encode()), "audio": audio, **extra}
    return {name: (filename, io.BytesIO(data)) for name, (filename, data) in parts.items()}


# content that does not match its claimed type ------------------------------------------------------------------


def test_real_synthesised_audio_is_accepted(client: TestClient, auth: dict[str, str]) -> None:
    assert client.post(URL, files=package(("tune.wav", WAV)), headers=auth).status_code == 201
    assert client.post(URL, files=package(("tune.mp3", MP3)), headers=auth).status_code == 201


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("tune.mp3", WAV),  # a WAV file calling itself MP3
        ("tune.wav", MP3),
        ("tune.flac", WAV),
        ("tune.mp3", b"<html>not audio at all</html>" * 10),
        ("tune.wav", WAV[:30]),  # cut off inside its header
        ("tune.mp3", MP3[:20]),
    ],
    ids=["wav-as-mp3", "mp3-as-wav", "wav-as-flac", "text-as-mp3", "truncated-wav-header", "truncated-mp3-header"],
)
def test_audio_whose_content_is_not_its_type_is_refused(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher, name: str, data: bytes
) -> None:
    response = client.post(URL, files=package((name, data)), headers=auth)
    assert response.status_code == 415, response.text
    assert "not" in response.json()["detail"]
    assert storage.objects == {}
    assert publisher.sent == []


def test_audio_cut_short_after_its_header_is_accepted_for_the_pipeline_to_decode(
    client: TestClient, auth: dict[str, str]
) -> None:
    """The decoders read what is there (a shorter song); the separation tests cover files they cannot read."""
    assert client.post(URL, files=package(("tune.wav", WAV[: len(WAV) // 3])), headers=auth).status_code == 201


def test_stems_that_are_not_mp3_inside_are_refused(client: TestClient, auth: dict[str, str]) -> None:
    stems = {"vocals": ("v.mp3", WAV), "accompaniment": ("a.mp3", MP3)}
    assert client.post(URL, files=package(("tune.wav", WAV), **stems), headers=auth).status_code == 415
    good = {"vocals": ("v.mp3", MP3), "accompaniment": ("a.mp3", MP3)}
    assert client.post(URL, files=package(("tune.wav", WAV), **good), headers=auth).status_code == 201


# size caps: one byte over each is refused, the cap itself is not ---------------------------------------------------

TINY_CAP_MB = "0.01"  # 10485 bytes: MAX_UPLOAD_MB caps each audio part
TINY_CAP = int(float(TINY_CAP_MB) * 1024 * 1024)


def padded_json(document: object, size: int) -> bytes:
    """``document`` as JSON followed by spaces, exactly ``size`` bytes long."""
    body = json.dumps(document).encode()
    return body + b" " * (size - len(body))


@pytest.mark.parametrize("part", ["audio", "vocals", "accompaniment"])
def test_each_audio_part_over_the_cap_is_refused_by_one_byte(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", TINY_CAP_MB)

    def post(size: int) -> int:
        parts = {"audio": ("tune.mp3", MP3), "vocals": ("v.mp3", MP3), "accompaniment": ("a.mp3", MP3)}
        parts[part] = (parts[part][0], MP3 + bytes(size - len(MP3)))  # MP3 frames then silence: still audio
        return client.post(URL, files=package(parts.pop("audio"), **parts), headers=auth).status_code

    assert post(TINY_CAP) == 201
    assert post(TINY_CAP + 1) == 413


def test_the_manifest_over_its_cap_is_refused_by_one_byte(client: TestClient, auth: dict[str, str]) -> None:
    from api import MAX_MANIFEST_BYTES

    def post(size: int) -> int:
        manifest = ("manifest.json", padded_json({"title": "Invented Tune"}, size))
        files = package(("tune.wav", WAV))
        files["manifest"] = (manifest[0], io.BytesIO(manifest[1]))
        return client.post(URL, files=files, headers=auth).status_code

    assert post(MAX_MANIFEST_BYTES) == 201
    assert post(MAX_MANIFEST_BYTES + 1) == 413


def test_the_lyrics_over_their_cap_are_refused_by_one_byte(client: TestClient, auth: dict[str, str]) -> None:
    from api import MAX_LYRICS_BYTES

    def post(size: int) -> int:
        lyrics = padded_json([{"text": "la", "start": 0, "duration": 1}], size)
        return client.post(URL, files=package(("tune.wav", WAV), lyrics=("lyrics.json", lyrics)), headers=auth).status_code

    assert post(MAX_LYRICS_BYTES) == 201
    assert post(MAX_LYRICS_BYTES + 1) == 413
