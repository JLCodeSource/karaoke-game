"""POST /api/v1/songs/ultrastar: a .txt with its audio, or a zip of a song folder, becomes a song that has its lyrics,
word timing and notes already, so only stems are made. Invented words and tunes."""

import io
import json
import zipfile

import httpx2
import pytest
from audio_fixtures import MP3, WAV
from conftest import API_KEY
from fakes import FakeCatalog, FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from helpers import use_catalog
from music_files import PNG

from shared.config import (
    AUDIO_COMMANDS_TOPIC,
    LYRICS_BUCKET,
    LYRICS_EVENTS_TOPIC,
    MELODY_BUCKET,
    SEPARATED_EVENTS_TOPIC,
    SEPARATION_VERSION,
    SOURCE_BUCKET,
    VOCALS_BUCKET,
)
from shared.schemas.audio_command import AudioProcessingCommandType
from store import SongStore
from tracker import record_event

URL = "/api/v1/songs/ultrastar"
TXT = """#VERSION:1.0.0
#TITLE:Test Tune
#ARTIST:Nobody
#AUDIO:tune.wav
#COVER:art.png
#BPM:120
#GAP:1000
: 0 4 0 La
: 4 4 2  la
* 8 4 4  lay
- 12
F 16 4 0 Hey
E
"""
HUMMED = "#TITLE:T\n#BPM:120\n: 0 4 0 ~\n: 4 4 2 ~\nE\n"  # notes, but no word to sing
Files = dict[str, tuple[str, bytes]]


def zipped(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def post(client: TestClient, files: Files, headers: dict[str, str], **form: str) -> httpx2.Response:
    return client.post(URL, files={k: (n, io.BytesIO(d)) for k, (n, d) in files.items()}, data=form, headers=headers)


def pair(txt: str = TXT) -> Files:
    return {"txt": ("song.txt", txt.encode()), "audio": ("tune.wav", WAV)}


def test_it_requires_the_api_key(client: TestClient, publisher: FakePublisher) -> None:
    assert client.post(URL, files={"txt": ("song.txt", io.BytesIO(TXT.encode()))}).status_code == 401
    assert publisher.sent == []


def test_a_txt_with_its_audio_becomes_a_song_with_its_lyrics_timing_and_notes(
    client: TestClient, auth: dict[str, str], storage: FakeStorage
) -> None:
    response = post(client, pair(), auth)
    assert response.status_code == 201
    body = response.json()
    song_id = body["song_id"]
    assert body["command"] == "split"

    manifest = json.loads(storage.objects[(SOURCE_BUCKET, f"{song_id}.manifest.json")])
    assert (manifest["manifest"]["title"], manifest["manifest"]["artist"]) == ("Test Tune", "Nobody")
    lines = json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.json")])
    assert [(item["text"], item["start"]) for item in lines] == [("La la lay", 1.0), ("Hey", 3.0)]
    words = json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.words.json")])
    assert words["source"] == "ultrastar"
    assert [w["text"] for w in words["lines"][0]["words"]] == ["La", "la", "lay"]
    notes = json.loads(storage.objects[(MELODY_BUCKET, f"{song_id}.json")])
    assert [(n["pitch"], n["start"], n.get("golden", False), n.get("freestyle", False)) for n in notes] == [
        (60, 1.0, False, False),
        (62, 1.5, False, False),
        (64, 2.0, True, False),
        (60, 3.0, False, True),
    ]


def test_it_separates_stems_but_asks_for_no_pitch_detection(
    client: TestClient, auth: dict[str, str], publisher: FakePublisher
) -> None:
    post(client, pair(), auth, quality="fast")
    [command] = publisher.commands(AUDIO_COMMANDS_TOPIC)
    assert command.command is AudioProcessingCommandType.SPLIT
    assert command.params is not None
    assert (command.params["quality"], command.params["skip_melody"]) == ("fast", True)
    assert [topic for topic, _, _ in publisher.sent if topic == LYRICS_EVENTS_TOPIC] == [LYRICS_EVENTS_TOPIC]


def test_the_song_serves_its_words_with_their_notes_before_any_processing(client: TestClient, auth: dict[str, str]) -> None:
    song_id = post(client, pair(), auth).json()["song_id"]
    notes = client.get(f"/songs/{song_id}/lyric-notes").json()
    assert notes["source"] == "ultrastar"
    assert [(w["text"], w["notes"]) for w in notes["words"]] == [("La", [0]), ("la", [1]), ("lay", [2]), ("Hey", [3])]


def test_a_zip_of_a_song_folder_is_read_for_the_txt_the_audio_and_the_cover(
    client: TestClient, auth: dict[str, str], storage: FakeStorage
) -> None:
    home = "Nobody - Test Tune"
    folder = zipped({f"{home}/song.txt": TXT.encode(), f"{home}/TUNE.WAV": WAV, f"{home}/art.png": PNG})
    response = post(client, {"archive": ("folder.zip", folder)}, auth)
    assert response.status_code == 201
    song_id = response.json()["song_id"]
    assert storage.objects[(SOURCE_BUCKET, f"{song_id}.wav")] == WAV
    assert storage.objects[(SOURCE_BUCKET, f"{song_id}.cover")] == PNG
    assert (MELODY_BUCKET, f"{song_id}.json") in storage.objects


def test_a_zip_with_one_audio_file_uses_it_whatever_the_header_calls_it(client: TestClient, auth: dict[str, str]) -> None:
    folder = zipped({"a.txt": TXT.replace("tune.wav", "gone.wav").encode(), "b.wav": WAV})
    assert post(client, {"archive": ("folder.zip", folder)}, auth).status_code == 201


@pytest.mark.asyncio
async def test_the_catalog_records_that_the_notes_came_with_the_song(client: TestClient, auth: dict[str, str]) -> None:
    catalog = FakeCatalog()
    use_catalog(client, catalog)
    song_id = post(client, pair(), auth, quality="fast").json()["song_id"]
    known = await catalog.get(song_id)
    assert known is not None
    assert known.doc.processing == {"separation": f"{SEPARATION_VERSION}/fast", "melody": "supplied"}


def test_the_same_source_ref_gives_the_same_song(client: TestClient, auth: dict[str, str]) -> None:
    use_catalog(client, FakeCatalog())
    first = post(client, pair(), auth, source_ref="ref:1")
    again = post(client, pair(), auth, source_ref="ref:1")
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["song_id"] == again.json()["song_id"]


@pytest.mark.parametrize(
    ("files", "status"),
    [
        ({}, 422),  # nothing sent
        ({"txt": ("song.txt", TXT.encode())}, 422),  # no audio
        ({"audio": ("tune.wav", WAV)}, 422),  # no txt
        ({"txt": ("song.txt", b"not a song"), "audio": ("tune.wav", WAV)}, 422),
        ({"txt": ("song.txt", TXT.encode()), "audio": ("tune.wav", b"not audio")}, 415),
        ({"txt": ("song.txt", TXT.encode()), "audio": ("tune.exe", WAV)}, 415),
        ({"txt": ("song.txt", HUMMED.encode()), "audio": ("tune.wav", WAV)}, 422),  # no words
        ({"archive": ("folder.zip", b"PK not a zip")}, 422),
        ({"archive": ("folder.zip", zipped({"readme.md": b"hi"}))}, 422),  # no txt
        ({"archive": ("folder.zip", zipped({"song.txt": TXT.encode()}))}, 422),  # no audio
        ({"archive": ("folder.zip", zipped({"song.txt": TXT.encode(), "a.wav": WAV, "b.wav": WAV}))}, 422),  # which audio?
        ({"archive": ("folder.zip", zipped({f"f{i}.txt": b"x" for i in range(500)}))}, 422),  # too many members
    ],
)
def test_what_cannot_be_used_is_refused_and_nothing_is_kept(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher, files: Files, status: int
) -> None:
    assert post(client, files, auth).status_code == status
    assert storage.objects == {}
    assert publisher.sent == []


def test_a_zip_that_claims_to_hold_more_than_the_limit_is_refused_before_it_is_unpacked(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    bomb = zipped({"song.txt": TXT.encode(), "tune.wav": b"\x00" * (3 * 1024 * 1024)})  # shrinks to a few KB
    assert len(bomb) < 100_000
    assert post(client, {"archive": ("folder.zip", bomb)}, auth).status_code == 413


def test_names_inside_a_zip_never_reach_a_path(client: TestClient, auth: dict[str, str], storage: FakeStorage) -> None:
    folder = zipped({"../../etc/song.txt": TXT.encode(), "/abs/tune.wav": WAV})
    assert post(client, {"archive": ("folder.zip", folder)}, auth).status_code == 201
    assert all(".." not in key and "/" not in key for _, key in storage.objects)


def test_a_cover_that_is_not_an_image_is_left_out(client: TestClient, auth: dict[str, str], storage: FakeStorage) -> None:
    folder = zipped({"song.txt": TXT.encode(), "tune.wav": WAV, "art.png": b"not an image"})
    song_id = post(client, {"archive": ("folder.zip", folder)}, auth).json()["song_id"]
    assert (SOURCE_BUCKET, f"{song_id}.cover") not in storage.objects


def test_a_wrong_api_key_is_refused(client: TestClient) -> None:
    assert post(client, pair(), {"X-API-Key": API_KEY + "x"}).status_code == 401


@pytest.mark.asyncio
async def test_a_finished_separation_does_not_align_a_song_whose_words_came_timed(
    client: TestClient, auth: dict[str, str], store: SongStore, storage: FakeStorage
) -> None:
    song_id = post(client, pair(), auth, quality="fast").json()["song_id"]
    await storage.put_bytes(VOCALS_BUCKET, store.vocals_key(song_id, "fast"), WAV)

    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})

    assert await store.get_aligned_lyrics(song_id) is None
    assert (await store.get_word_lyrics(song_id)) is not None


def test_audio_past_the_default_body_cap_is_accepted_through_the_real_app(
    client: TestClient, auth: dict[str, str], storage: FakeStorage
) -> None:
    """The body-size middleware sits in front of the route: a real song is bigger than its 1 MiB default."""
    audio = MP3 + bytes(3 * 1024 * 1024)  # MP3 frames then silence: still audio, and well within MAX_UPLOAD_MB
    response = post(client, {"txt": ("song.txt", TXT.encode()), "audio": ("tune.mp3", audio)}, auth)
    assert response.status_code == 201, response.text
    assert storage.objects[(SOURCE_BUCKET, f"{response.json()['song_id']}.mp3")] == audio


def test_a_zip_past_the_default_body_cap_is_accepted_through_the_real_app(client: TestClient, auth: dict[str, str]) -> None:
    # stored, not deflated, so the silence does not shrink and the body really is past the cap
    stored = io.BytesIO()
    with zipfile.ZipFile(stored, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("song.txt", TXT.encode())
        archive.writestr("tune.wav", WAV + bytes(2 * 1024 * 1024))
    assert len(stored.getvalue()) > 1024 * 1024
    assert post(client, {"archive": ("folder.zip", stored.getvalue())}, auth).status_code == 201
