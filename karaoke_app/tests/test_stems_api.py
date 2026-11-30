"""Which separation options a song has stems for, and which one is active."""

import uuid

import pytest
import pytest_asyncio
from conftest import API_KEY
from fakes import FakeCatalog, FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, use_catalog

from catalog import SongDoc
from shared.config import ACCOMPANIMENT_BUCKET, SEPARATION_VERSION, VOCALS_BUCKET
from store import SongStore

HEADERS = {"X-API-Key": API_KEY}


async def separated(storage: FakeStorage, song_id: str, option: str) -> None:
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_{option}_vocals.mp3", f"voice-{option}".encode())
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}_{option}_accompaniment.mp3", f"band-{option}".encode())


@pytest_asyncio.fixture
async def two_options(store: SongStore, storage: FakeStorage, song_id: str) -> str:
    await add_song(store, song_id)  # active on "high", the default
    await separated(storage, song_id, "high")
    await separated(storage, song_id, "melband")
    return song_id


@pytest.mark.asyncio
async def test_the_api_says_which_options_exist_and_which_is_active(client: TestClient, two_options: str) -> None:
    body = client.get(f"/api/v1/songs/{two_options}/stems").json()
    assert body == {"active": "high", "options": ["high", "melband"], "stems": {}}


@pytest.mark.asyncio
async def test_a_song_without_stems_has_no_options(client: TestClient, store: SongStore, song_id: str) -> None:
    await add_song(store, song_id)
    assert client.get(f"/api/v1/songs/{song_id}/stems").json() == {"active": "high", "options": [], "stems": {}}


@pytest.mark.asyncio
async def test_the_api_lists_the_stems_an_option_kept_beside_its_pair(
    client: TestClient, two_options: str, storage: FakeStorage
) -> None:
    await separated(storage, two_options, "stems6")
    for name in ("piano", "drums"):
        await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{two_options}_stems6_{name}.mp3", name.encode())
    body = client.get(f"/api/v1/songs/{two_options}/stems").json()
    assert body["options"] == ["high", "melband", "stems6"]
    assert body["stems"] == {"stems6": ["drums", "piano"]}  # the ones that exist, in the registry's order


def test_stems_of_an_unknown_song_are_404(client: TestClient) -> None:
    assert client.get(f"/api/v1/songs/{uuid.uuid4()}/stems").status_code == 404
    assert client.get("/api/v1/songs/not-a-uuid/stems").status_code == 404


@pytest.mark.asyncio
async def test_the_audio_routes_play_the_active_option_or_the_one_asked_for(client: TestClient, two_options: str) -> None:
    assert client.get(f"/data/vocals/{two_options}").content == b"voice-high"
    assert client.get(f"/data/vocals/{two_options}?option=melband").content == b"voice-melband"
    assert client.get(f"/data/accompaniment/{two_options}?option=melband").content == b"band-melband"
    assert client.get(f"/data/vocals/{two_options}?option=fast").status_code == 404  # not separated with it
    assert client.get(f"/data/vocals/{two_options}?option=../x").status_code == 404


@pytest.mark.asyncio
async def test_choosing_an_option_makes_it_active_and_redoes_the_notes(
    client: TestClient, two_options: str, publisher: FakePublisher
) -> None:
    catalog = FakeCatalog()
    await catalog.add(two_options, SongDoc(title="t", processing={"separation": f"{SEPARATION_VERSION}/high"}))
    use_catalog(client, catalog)
    url = f"/api/v1/songs/{two_options}/stems/active"
    assert client.put(url, json={"option": "melband"}).status_code == 401
    response = client.put(url, json={"option": "melband"}, headers=HEADERS)
    assert (response.status_code, response.json()["command"]) == (202, "extract_melody")
    assert client.get(f"/api/v1/songs/{two_options}/stems").json() == {
        "active": "melband",
        "options": ["high", "melband"],
        "stems": {},
    }
    assert client.get(f"/data/vocals/{two_options}").content == b"voice-melband"
    params = publisher.commands()[-1].params
    assert params is not None
    assert params["audio_path"] == f"minio://{VOCALS_BUCKET}/{two_options}_melband_vocals.mp3"
    assert catalog.songs[two_options].doc.processing["separation"] == f"{SEPARATION_VERSION}/melband"


@pytest.mark.asyncio
@pytest.mark.parametrize(("option", "code"), [("fast", 409), ("ultra", 422)])
async def test_an_option_that_was_not_run_or_does_not_exist_cannot_be_chosen(
    client: TestClient, two_options: str, option: str, code: int
) -> None:
    response = client.put(f"/api/v1/songs/{two_options}/stems/active", json={"option": option}, headers=HEADERS)
    assert response.status_code == code
    assert client.get(f"/api/v1/songs/{two_options}/stems").json()["active"] == "high"


def test_choosing_for_an_unknown_song_is_404(client: TestClient) -> None:
    response = client.put(f"/api/v1/songs/{uuid.uuid4()}/stems/active", json={"option": "high"}, headers=HEADERS)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_choosing_while_the_broker_is_away_is_503(
    client: TestClient, two_options: str, publisher: FakePublisher
) -> None:
    publisher.fail = True
    response = client.put(f"/api/v1/songs/{two_options}/stems/active", json={"option": "melband"}, headers=HEADERS)
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_a_kept_stem_of_an_option_is_served_as_audio(client: TestClient, two_options: str, storage: FakeStorage) -> None:
    await separated(storage, two_options, "stems6")
    for name in ("piano", "drums"):
        await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{two_options}_stems6_{name}.mp3", name.encode())
    response = client.get(f"/data/stems/{two_options}/stems6/drums")
    assert (response.status_code, response.content, response.headers["content-type"]) == (200, b"drums", "audio/mpeg")
    assert client.get(f"/data/stems/{two_options}/stems6/piano", headers={"Range": "bytes=0-1"}).content == b"pi"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("option", "stem"),
    [
        ("stems6", "guitar"),  # not stored for this song
        ("stems6", "bass"),  # a stem the option keeps, but this song has none
        ("stems6", "../x"),
        ("high", "drums"),  # an option that keeps no stems
        ("fast", "drums"),  # an option the song was not separated with
        ("ultra", "drums"),  # not an option at all
        ("../x", "drums"),
    ],
)
async def test_an_unknown_option_or_stem_is_404(
    client: TestClient, two_options: str, storage: FakeStorage, option: str, stem: str
) -> None:
    await separated(storage, two_options, "stems6")
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{two_options}_stems6_drums.mp3", b"drums")
    assert client.get(f"/data/stems/{two_options}/{option}/{stem}").status_code == 404


def test_a_kept_stem_of_an_unknown_song_is_404(client: TestClient) -> None:
    assert client.get(f"/data/stems/{uuid.uuid4()}/stems6/drums").status_code == 404
    assert client.get("/data/stems/not-a-uuid/stems6/drums").status_code == 404
