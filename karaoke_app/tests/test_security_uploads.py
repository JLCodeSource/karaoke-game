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
