"""POST /api/v1/songs: authentication, validation, what gets stored and which command is queued."""

import io
import json
import re
from collections.abc import Callable

import pytest
from audio_fixtures import WAV, synth_mp3
from fakes import FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from music_files import PNG

from shared.config import (
    ACCOMPANIMENT_BUCKET,
    AUDIO_COMMANDS_TOPIC,
    LYRICS_BUCKET,
    LYRICS_EVENTS_TOPIC,
    SOURCE_BUCKET,
    VOCALS_BUCKET,
)
from shared.schemas.song_package import SONG_ID_PATTERN

URL = "/api/v1/songs"
AUDIO = WAV  # real (synthesised) audio: the API checks that the content is the type it claims
VOCALS, BACKING = synth_mp3(3), synth_mp3(4)


Upload = tuple[str, io.BytesIO] | tuple[str, io.BytesIO, str]  # (file name, content[, media type])


def files(
    manifest: dict[str, str] | bytes | None = None,
    audio: tuple[str, bytes] | None = ("tune.wav", AUDIO),
    **extra: tuple[str, bytes],
) -> dict[str, Upload]:
    body = (
        manifest
        if isinstance(manifest, bytes)
        else json.dumps(manifest if manifest is not None else {"title": "Test Tune"}).encode()
    )
    out: dict[str, Upload] = {"manifest": ("manifest.json", io.BytesIO(body), "application/json")}
    if audio:
        out["audio"] = (audio[0], io.BytesIO(audio[1]))
    for name, (filename, data) in extra.items():
        out[name] = (filename, io.BytesIO(data))
    return out


def test_ingest_requires_the_api_key(client: TestClient, publisher: FakePublisher) -> None:
    assert client.post(URL, files=files()).status_code == 401
    assert client.post(URL, files=files(), headers={"X-API-Key": "wrong"}).status_code == 401
    assert publisher.sent == []


def test_ingest_is_disabled_without_a_configured_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KARAOKE_API_KEY")
    response = client.post(URL, files=files(), headers={"X-API-Key": "anything"})
    assert response.status_code == 503
    assert "KARAOKE_API_KEY" in response.json()["detail"]


def test_ingest_stores_the_package_and_queues_a_split(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher
) -> None:
    response = client.post(URL, files=files({"title": "Test Tune", "artist": "Nobody", "quality": "fast"}), headers=auth)
    assert response.status_code == 201
    body = response.json()
    song_id = body["song_id"]
    assert SONG_ID_PATTERN.match(song_id)
    assert body["command"] == "split"
    assert body["status_url"] == f"/songs/{song_id}/status"

    assert storage.objects[(SOURCE_BUCKET, f"{song_id}.wav")] == AUDIO
    manifest = json.loads(storage.objects[(SOURCE_BUCKET, f"{song_id}.manifest.json")])
    assert manifest["manifest"]["title"] == "Test Tune"
    assert manifest["audio_key"] == f"{song_id}.wav"

    ((topic, _, key),) = publisher.sent
    assert (topic, key) == (AUDIO_COMMANDS_TOPIC, song_id)
    (command,) = publisher.commands()
    assert command.command == "split"
    assert command.params == {"source_key": f"{song_id}.wav", "quality": "fast"}


def test_ingest_with_lyrics_stores_them_as_a_list_and_announces_them(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher, lyrics_json: bytes
) -> None:
    response = client.post(URL, files=files(lyrics=("lyrics.json", lyrics_json)), headers=auth)
    assert response.status_code == 201
    song_id = response.json()["song_id"]
    stored = json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.json")])
    assert isinstance(stored, list)
    assert stored[0] == {"text": "la la la", "start": 0.0, "duration": 1.0}
    assert [topic for topic, _, _ in publisher.sent] == [AUDIO_COMMANDS_TOPIC, LYRICS_EVENTS_TOPIC]


def test_ingest_wrapped_lyrics_are_normalised_to_a_list(
    client: TestClient, auth: dict[str, str], storage: FakeStorage
) -> None:
    wrapped = json.dumps({"lyrics": [{"text": "la", "start": 0, "duration": 1}], "metadata": {}}).encode()
    song_id = client.post(URL, files=files(lyrics=("l.json", wrapped)), headers=auth).json()["song_id"]
    assert json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.json")]) == [{"text": "la", "start": 0.0, "duration": 1.0}]


def test_ingest_with_stems_skips_separation(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher
) -> None:
    response = client.post(URL, files=files(vocals=("v.mp3", VOCALS), accompaniment=("a.mp3", BACKING)), headers=auth)
    assert response.status_code == 201
    song_id = response.json()["song_id"]
    assert response.json()["command"] == "extract_melody"
    assert storage.objects[(VOCALS_BUCKET, f"{song_id}_supplied_vocals.mp3")] == VOCALS
    assert storage.objects[(ACCOMPANIMENT_BUCKET, f"{song_id}_supplied_accompaniment.mp3")] == BACKING
    assert publisher.commands()[0].command == "extract_melody"
    assert (publisher.commands()[0].params or {})["audio_path"] == f"minio://{VOCALS_BUCKET}/{song_id}_supplied_vocals.mp3"


@pytest.mark.parametrize(
    ("package", "status"),
    [
        (lambda: files(manifest=b"not json"), 422),
        (lambda: files(manifest={"title": ""}), 422),
        (lambda: files(manifest={"title": "t", "link": "https://example.com"}), 422),  # unknown field
        (lambda: files(audio=("tune.exe", AUDIO)), 415),
        (lambda: files(audio=("tune.wav", b"")), 422),
        (lambda: files(vocals=("v.mp3", b"x")), 422),  # one stem without the other
        (lambda: files(vocals=("v.wav", b"x"), accompaniment=("a.wav", b"x")), 415),
        (lambda: files(lyrics=("l.json", b"{broken")), 422),
        (lambda: files(lyrics=("l.json", b'"just a string"')), 422),
    ],
)
def test_ingest_rejects_bad_packages(
    client: TestClient,
    auth: dict[str, str],
    publisher: FakePublisher,
    storage: FakeStorage,
    package: Callable[[], dict[str, Upload]],
    status: int,
) -> None:
    response = client.post(URL, files=package(), headers=auth)
    assert response.status_code == status, response.text
    assert publisher.sent == []
    assert storage.objects == {}, "nothing may be stored for a rejected package"


def test_ingest_requires_audio_and_manifest(client: TestClient, auth: dict[str, str]) -> None:
    assert client.post(URL, files=files(audio=None), headers=auth).status_code == 422
    assert client.post(URL, files={"audio": ("a.wav", io.BytesIO(AUDIO))}, headers=auth).status_code == 422


def test_ingest_enforces_the_size_limit(client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.001")  # about 1 KB
    assert client.post(URL, files=files(audio=("tune.wav", b"x" * 5000)), headers=auth).status_code == 413


def test_ingest_cleans_up_when_the_broker_is_down(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher, lyrics_json: bytes
) -> None:
    publisher.fail = True
    response = client.post(URL, files=files(lyrics=("l.json", lyrics_json)), headers=auth)
    assert response.status_code == 503
    assert storage.objects == {}


def test_each_ingest_gets_its_own_uuid(client: TestClient, auth: dict[str, str]) -> None:
    ids = {client.post(URL, files=files(), headers=auth).json()["song_id"] for _ in range(3)}
    assert len(ids) == 3
    assert all(re.fullmatch(r"[0-9a-f-]{36}", i) for i in ids)


def test_an_upload_may_bring_the_songs_cover(client: TestClient, auth: dict[str, str]) -> None:
    created = client.post(URL, files=files(cover=("cover.png", PNG)), headers=auth)
    assert created.status_code == 201
    shown = client.get(f"/api/v1/songs/{created.json()['song_id']}/cover")
    assert (shown.status_code, shown.content, shown.headers["content-type"]) == (200, PNG, "image/png")


def test_a_cover_that_is_not_an_image_is_refused_and_nothing_is_kept(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher
) -> None:
    refused = client.post(URL, files=files(cover=("cover.png", b"<svg onload=alert(1)>")), headers=auth)
    assert refused.status_code == 415
    assert "cover" in refused.json()["detail"]
    assert SOURCE_BUCKET not in storage.buckets
    assert publisher.sent == []
