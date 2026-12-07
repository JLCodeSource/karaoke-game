"""GET /api/v1/songs/{id}/ultrastar: a host downloads a song as a zip an UltraStar player (or this app) can read."""

import io
import json
import tempfile
import zipfile

import pytest
from audio_fixtures import WAV
from conftest import API_KEY, HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish
from music_files import PNG

from shared.config import LYRICS_BUCKET, MELODY_BUCKET, SOURCE_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore
from ultrastar import parse_ultrastar

TXT = """#VERSION:1.0.0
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
HOST = HOST_SESSION


def path(song_id: str) -> str:
    return f"/api/v1/songs/{song_id}/ultrastar"


async def seed(store: SongStore, song_id: str, *, title: str = "Test Tune", cover: bool = True) -> None:
    """A song that came from an UltraStar file: lines, word timing, notes and a cover."""
    song = parse_ultrastar(TXT.encode())
    await store.put_song(song_id, SongManifest(title=title, artist="Nobody"), WAV, ".wav", lyrics=song.lyric_lines())
    await store.put_word_lyrics(song_id, song.word_lyrics())
    await store.put_melody(song_id, [n.model_dump() for n in song.melody()])
    if cover:
        await store.put_cover(song_id, PNG)


def members(response_content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(response_content)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


@pytest.mark.asyncio
async def test_only_a_host_may_download(client: TestClient, store: SongStore, song_id: str) -> None:
    await seed(store, song_id)
    assert client.get(path(song_id)).status_code == 401
    assert client.get(path(song_id), headers={"X-API-Key": API_KEY}).status_code == 401
    assert client.get(path(song_id), headers=HOST).status_code == 200


@pytest.mark.asyncio
async def test_the_zip_holds_the_txt_the_audio_and_the_cover_under_the_names_the_txt_gives(
    client: TestClient, store: SongStore, song_id: str
) -> None:
    await seed(store, song_id)
    response = client.get(path(song_id), headers=HOST)
    assert response.headers["content-type"] == "application/zip"
    assert 'filename="Nobody - Test Tune.zip"' in response.headers["content-disposition"]
    files = members(response.content)
    assert sorted(files) == ["Nobody - Test Tune.png", "Nobody - Test Tune.txt", "Nobody - Test Tune.wav"]
    song = parse_ultrastar(files["Nobody - Test Tune.txt"])
    assert (song.audio, song.cover) == ("Nobody - Test Tune.wav", "Nobody - Test Tune.png")
    assert files["Nobody - Test Tune.wav"] == WAV
    assert files["Nobody - Test Tune.png"] == PNG


@pytest.mark.asyncio
async def test_importing_the_zip_gives_the_same_words_timings_and_pitches(
    client: TestClient, auth: dict[str, str], store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await seed(store, song_id)
    zipped = client.get(path(song_id), headers=HOST).content
    imported = client.post("/api/v1/songs/ultrastar", files={"archive": ("song.zip", io.BytesIO(zipped))}, headers=auth)
    assert imported.status_code == 201
    new_id = imported.json()["song_id"]

    again = json.loads(storage.objects[(MELODY_BUCKET, f"{new_id}.json")])
    first = json.loads(storage.objects[(MELODY_BUCKET, f"{song_id}.json")])
    assert [n["pitch"] for n in again] == [n["pitch"] for n in first]
    assert all(abs(a["start"] - b["start"]) <= 0.05 for a, b in zip(again, first, strict=True))
    lines = json.loads(storage.objects[(LYRICS_BUCKET, f"{new_id}.json")])
    assert [line["text"] for line in lines] == ["La la lay", "Hey ho"]
    assert (SOURCE_BUCKET, f"{new_id}.cover") in storage.objects


@pytest.mark.asyncio
async def test_a_song_with_only_lyric_lines_is_exported_with_its_words_spread_over_each_line(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    lines = [LyricItem(text="la la la", start=1.0, duration=3.0)]
    await add_song(store, song_id, lyrics=lines)
    await finish(storage, song_id, [{"pitch": 60, "start": 1.0, "duration": 1.0}])
    files = members(client.get(path(song_id), headers=HOST).content)
    song = parse_ultrastar(files["Nobody - Test Tune.txt"])
    assert [w.text for line in song.word_lyrics().lines for w in line.words] == ["la", "la", "la"]


@pytest.mark.asyncio
async def test_names_in_the_zip_are_plain_file_names_whatever_the_title_says(
    client: TestClient, store: SongStore, song_id: str
) -> None:
    await seed(store, song_id, title='../../etc/pass"wd\r\nX: y')
    response = client.get(path(song_id), headers=HOST)
    names = list(members(response.content))
    assert all("/" not in n and "\\" not in n and not n.startswith(".") and ".." not in n for n in names)
    assert "\n" not in response.headers["content-disposition"]
    header = members(response.content)[next(n for n in names if n.endswith(".txt"))].decode()
    assert "\r" not in header.split("#TITLE:")[1].split("\n")[0]


def test_an_unknown_song_is_a_404(client: TestClient, song_id: str) -> None:
    assert client.get(path(song_id), headers=HOST).status_code == 404
    assert client.get(path("not-an-id"), headers=HOST).status_code == 404


@pytest.mark.asyncio
async def test_a_song_without_lyrics_or_notes_is_a_409(client: TestClient, store: SongStore, song_id: str) -> None:
    await add_song(store, song_id)
    assert client.get(path(song_id), headers=HOST).status_code == 409


@pytest.mark.asyncio
async def test_the_zip_is_streamed_and_no_temporary_file_is_made(
    client: TestClient, store: SongStore, song_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed(store, song_id)

    def refuse(*_: object, **__: object) -> None:
        pytest.fail("a temporary file was made")

    for name in ("TemporaryFile", "NamedTemporaryFile", "SpooledTemporaryFile", "mkstemp"):
        monkeypatch.setattr(tempfile, name, refuse)
    response = client.get(path(song_id), headers=HOST)
    assert response.status_code == 200
    assert "content-length" not in response.headers  # chunked: the zip is never held whole
    assert zipfile.is_zipfile(io.BytesIO(response.content))


@pytest.mark.asyncio
async def test_downloads_are_rate_limited_per_address(
    client: TestClient, store: SongStore, song_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed(store, song_id)
    monkeypatch.setenv("RATE_LIMIT_EXPORTS", "2")
    assert [client.get(path(song_id), headers=HOST).status_code for _ in range(2)] == [200, 200]
    third = client.get(path(song_id), headers=HOST)
    assert third.status_code == 429
    assert int(third.headers["retry-after"]) >= 1
