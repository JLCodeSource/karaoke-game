"""POST /api/v1/music/import: chosen songs from the music folder go into the catalog like an upload."""

import asyncio
import hashlib
import importlib
from collections.abc import Callable
from pathlib import Path

import pytest
from audio_fixtures import synth_wav, wav_declaring
from conftest import API_KEY
from fakes import FakeCatalog, FakePublisher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import use_catalog
from music_files import PNG, fake_internet, make_wav
from sqlalchemy import text

import deps
from db import make_engine
from settings import get_settings
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.lyrics_event import LyricsEvent, LyricsEventStatus
from shared.utils.minio import MinioClient
from store import SongStore

URL = "/api/v1/music/import"
SOUND = synth_wav(1.0)
LANTERNS = "Invented Band/lanterns.wav"


def _param(command: AudioProcessingCommand, name: str) -> object:
    """One of a queued command's params, None when it has none of that name."""
    return (command.params or {}).get(name)


def _first_runs(publisher: FakePublisher) -> list[AudioProcessingCommand]:
    """The commands an import queued for its songs' first runs, without the later options."""
    return [command for command in publisher.commands() if not _param(command, "later")]


@pytest.fixture(autouse=True)
def _key(request: pytest.FixtureRequest) -> None:
    """An import is an upload: every request of a test's client carries the API key, unless the test removes it."""
    if "client" in request.fixturenames:
        request.getfixturevalue("client").headers["X-API-Key"] = API_KEY


@pytest.fixture
def music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / LANTERNS, title="Paper Lanterns", artist="The Invented Band", art=PNG, sound=SOUND)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    return root


@pytest.fixture
def catalog_rows(database_url: str) -> Callable[[], int]:
    """How many songs the real catalog holds now (it starts empty: the database lives for the whole run)."""

    async def count() -> int:
        engine = make_engine(database_url)
        try:
            async with engine.connect() as conn:
                return int((await conn.execute(text("SELECT count(*) FROM songs"))).scalar_one())
        finally:
            await engine.dispose()

    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE songs CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    return lambda: asyncio.run(count())


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    use_catalog(client, fake)
    return fake


@pytest.mark.asyncio
async def test_a_song_is_imported_like_an_upload(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore, publisher: FakePublisher
) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]})
    assert response.status_code == 200
    [result] = response.json()["results"]
    assert (result["path"], result["status"], result["reason"]) == (LANTERNS, "imported", None)

    row = catalog.songs[result["song_id"]]
    assert row.source_ref == f"file:{hashlib.sha256((music / LANTERNS).read_bytes()).hexdigest()}"
    assert (row.doc.title, row.doc.artist, row.doc.has_cover) == ("Paper Lanterns", "The Invented Band", True)
    assert await store.get_cover(result["song_id"]) == (PNG, "image/png")
    assert [c.song_id for c in _first_runs(publisher)] == [result["song_id"]], "it goes on to separation and notes"


@pytest.mark.usefixtures("music", "catalog")
def test_another_site_cannot_start_an_import(client: TestClient) -> None:
    response = client.post(URL, json={"paths": [LANTERNS]}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_importing_the_same_file_again_returns_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, publisher: FakePublisher
) -> None:
    first = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
    queued = len(publisher.commands())
    (music / "copy.wav").write_bytes((music / LANTERNS).read_bytes())  # the same audio under another name
    second, third = client.post(URL, json={"paths": [LANTERNS, "copy.wav"]}).json()["results"]
    assert (second["status"], second["song_id"]) == ("already_there", first["song_id"])
    assert (third["status"], third["song_id"]) == ("already_there", first["song_id"])
    assert len(catalog.songs) == 1
    assert len(publisher.commands()) == queued, "an existing song is not processed again"


@pytest.mark.integration
@pytest.mark.usefixtures("music")
def test_importing_twice_on_real_postgres_and_minio(
    minio_storage: MinioClient,
    database_url: str,
    catalog_rows: Callable[[], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The app on a real Postgres and MinIO: the second import of a file adds no row, no object and no command."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    publisher = FakePublisher()
    app = importlib.import_module("main").app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[deps.get_publisher] = lambda: publisher
    try:
        with TestClient(app) as client:
            client.headers["X-API-Key"] = API_KEY
            first = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
            again = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]
    finally:
        app.dependency_overrides.clear()
    assert first["status"] == "imported"
    assert (again["status"], again["song_id"]) == ("already_there", first["song_id"])
    assert catalog_rows() == 1
    assert len(asyncio.run(minio_storage.list_objects(get_settings().source_bucket))) == 3  # audio, manifest, cover
    assert len(_first_runs(publisher)) == 1


@pytest.mark.asyncio
async def test_timed_lyrics_beside_the_file_go_in_with_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore, publisher: FakePublisher
) -> None:
    (music / LANTERNS).with_suffix(".lrc").write_text("[00:01.00]paper lanterns\n[00:02.50]drifting home\n")
    song_id = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]["song_id"]
    assert [(i.text, i.start) for i in await store.get_lyrics(song_id)] == [("paper lanterns", 1.0), ("drifting home", 2.5)]
    assert catalog.songs[song_id].doc.has_lyrics
    events = [m for t, m, _ in publisher.sent if t == get_settings().lyrics_events_topic]
    assert [(e.song_id, e.status) for e in events if isinstance(e, LyricsEvent)] == [(song_id, LyricsEventStatus.COMPLETE)]


@pytest.mark.asyncio
async def test_untimed_lyrics_in_the_tags_are_kept_as_plain_lyrics(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore
) -> None:
    make_wav(
        music / "quiet.wav",
        title="Quiet Orbit",
        artist="Night Choir",
        plain_lyrics="round and round\n\nand round",
        sound=SOUND,
    )
    song_id = client.post(URL, json={"paths": ["quiet.wav"]}).json()["results"][0]["song_id"]
    assert await store.get_plain_lyrics(song_id) == ["round and round", "and round"]
    assert catalog.songs[song_id].doc.has_lyrics
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.has_lyrics


@pytest.fixture
def found_online(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_internet(monkeypatch, seconds=1.0)


@pytest.mark.usefixtures("found_online")
@pytest.mark.asyncio
async def test_what_enrichment_found_goes_in_with_the_song(
    client: TestClient, music: Path, catalog: FakeCatalog, store: SongStore
) -> None:
    make_wav(music / "orbit.wav", title="Quiet Orbit", artist="Night Choir", sound=SOUND)  # no lyrics, no cover
    assert client.post("/api/v1/music/enrich", json={"path": "orbit.wav"}).status_code == 200
    song_id = client.post(URL, json={"paths": ["orbit.wav"]}).json()["results"][0]["song_id"]
    assert [i.text for i in await store.get_lyrics(song_id)] == ["round", "and round"]
    assert await store.get_cover(song_id) == (PNG, "image/png")
    assert (catalog.songs[song_id].doc.has_lyrics, catalog.songs[song_id].doc.has_cover) == (True, True)


@pytest.mark.usefixtures("found_online", "catalog")
@pytest.mark.asyncio
async def test_a_file_without_a_lookup_is_imported_as_it_is(client: TestClient, music: Path, store: SongStore) -> None:
    """Importing never goes to the internet itself: only what an earlier lookup found is used."""
    make_wav(music / "orbit.wav", title="Quiet Orbit", artist="Night Choir", sound=SOUND)
    song_id = client.post(URL, json={"paths": ["orbit.wav"]}).json()["results"][0]["song_id"]
    assert await store.get_lyrics(song_id) == []
    assert await store.get_cover(song_id) is None


@pytest.mark.usefixtures("catalog")
def test_each_path_has_its_own_result_and_a_bad_one_stops_nothing(
    client: TestClient, music: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "secret.wav").write_bytes(SOUND)
    (music / "link.wav").symlink_to(tmp_path / "secret.wav")  # a link that leads out of the folder
    (music / "notes.txt").write_text("not audio")
    (music / "broken.wav").write_bytes(b"RIFF not really a wave file")
    (music / "long.wav").write_bytes(wav_declaring(31 * 60))
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.1")  # the upload limit applies to every imported file
    paths = ["../secret.wav", "link.wav", "/etc/passwd", "missing.wav", "notes.txt", "broken.wav"]
    paths += ["long.wav", LANTERNS]
    results = client.post(URL, json={"paths": paths}).json()["results"]
    assert [(r["path"], r["status"]) for r in results] == [(p, "failed") for p in paths[:-1]] + [(LANTERNS, "imported")]
    reasons = {r["path"]: r["reason"] for r in results}
    assert reasons["../secret.wav"] == reasons["link.wav"] == reasons["/etc/passwd"] == "Not a path inside the music folder"
    assert reasons["missing.wav"] == reasons["notes.txt"] == reasons["broken.wav"] == "Not readable audio"
    assert "longer than the 30 minute limit" in reasons["long.wav"]


@pytest.mark.usefixtures("music", "catalog")
def test_a_file_over_the_upload_limit_is_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.0001")
    [result] = client.post(URL, json={"paths": [LANTERNS]}).json()["results"]
    assert (result["status"], result["song_id"]) == ("failed", None)
    assert "larger than the" in result["reason"]


@pytest.mark.usefixtures("music", "catalog")
def test_the_same_path_twice_in_a_request_is_imported_once(client: TestClient) -> None:
    results = client.post(URL, json={"paths": [LANTERNS, LANTERNS]}).json()["results"]
    assert [r["status"] for r in results] == ["imported"]


@pytest.mark.usefixtures("music", "catalog")
@pytest.mark.parametrize("body", [{}, {"paths": []}, {"paths": [""]}, {"paths": ["a.wav"] * 51}, {"paths": "a.wav"}])
def test_a_request_needs_one_to_fifty_paths(client: TestClient, body: dict[str, object]) -> None:
    assert client.post(URL, json=body).status_code == 422


@pytest.mark.usefixtures("music")
def test_without_a_catalog_there_is_nothing_to_import_into(client: TestClient) -> None:
    assert client.post(URL, json={"paths": [LANTERNS]}).status_code == 503


def test_without_a_music_folder(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSIC_ROOT", raising=False)
    assert client.post(URL, json={"paths": [LANTERNS]}).status_code == 404


@pytest.mark.usefixtures("music", "catalog")
@pytest.mark.parametrize("key", [None, "", "not-the-key"])
def test_an_import_needs_the_api_key_like_an_upload(client: TestClient, publisher: FakePublisher, key: str | None) -> None:
    """Importing creates songs and queues separation for each, so the guest of a LAN cannot start it."""
    del client.headers["X-API-Key"]
    headers = {} if key is None else {"X-API-Key": key}
    assert client.post(URL, json={"paths": [LANTERNS]}, headers=headers).status_code == 401
    assert publisher.commands() == []


def _splits(publisher: FakePublisher) -> list[tuple[str, bool]]:
    """Each SPLIT queued, in order: its option and whether it is a later run."""
    return [
        (str(_param(c, "quality")), bool(_param(c, "later")))
        for c in publisher.commands()
        if c.command is AudioProcessingCommandType.SPLIT
    ]


@pytest.mark.usefixtures("music", "catalog")
def test_an_import_runs_the_fastest_option_first_and_the_others_later_fastest_first(
    client: TestClient, publisher: FakePublisher, store: SongStore
) -> None:
    [result] = client.post(URL, json={"paths": [LANTERNS]}).json()["results"]

    assert _splits(publisher) == [("fast", False), ("melband", True), ("high", True), ("bsr368", True)]
    assert {c.song_id for c in publisher.commands()} == {result["song_id"]}
    assert len({_param(c, "source_key") for c in publisher.commands()}) == 1, "all from the one original"
    stored = asyncio.run(store.get_song(result["song_id"]))
    assert stored is not None
    assert stored.active_option == "fast", "the song plays the first run's stems"


@pytest.mark.usefixtures("music", "catalog")
def test_the_import_options_are_a_setting(
    client: TestClient, publisher: FakePublisher, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IMPORT_SEPARATION_OPTIONS", "bsr368, high")
    client.post(URL, json={"paths": [LANTERNS]})
    assert _splits(publisher) == [("high", False), ("bsr368", True)]


def test_an_unknown_import_option_stops_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IMPORT_SEPARATION_OPTIONS", "fast,warp9")
    with pytest.raises(ValueError, match="warp9"):
        get_settings()


ULTRASTAR_SIDECAR = "#TITLE:Paper Lanterns\n#BPM:120\n#GAP:1000\n: 0 4 0 Pa\n: 4 4 2 per\n- 8\n: 12 4 4 lan\nE\n"
TTML_SIDECAR = (
    '<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="1s" end="3s">'
    '<span begin="1s" end="1.5s">Paper</span><span begin="1.5s" end="2.5s"> lanterns</span></p></div></body></tt>'
)


@pytest.mark.asyncio
@pytest.mark.usefixtures("catalog")
async def test_an_ultrastar_file_beside_the_song_gives_words_and_notes_and_skips_pitch_detection(
    client: TestClient, music: Path, store: SongStore, publisher: FakePublisher
) -> None:
    (music / LANTERNS).with_suffix(".txt").write_text(ULTRASTAR_SIDECAR)
    song_id = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]["song_id"]
    assert [i.start for i in await store.get_lyrics(song_id)] == [1.0, 2.5]
    words = await store.get_word_lyrics(song_id)
    assert words is not None
    assert words.source == "ultrastar"
    melody = await store.get_melody(song_id)
    assert melody is not None
    assert [note["pitch"] for note in melody] == [48, 50, 52]
    [first] = _first_runs(publisher)
    assert _param(first, "skip_melody") is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("catalog")
async def test_word_timed_lyrics_beside_the_song_are_kept_as_the_files_own(
    client: TestClient, music: Path, store: SongStore, publisher: FakePublisher
) -> None:
    (music / LANTERNS).with_suffix(".ttml").write_text(TTML_SIDECAR)
    song_id = client.post(URL, json={"paths": [LANTERNS]}).json()["results"][0]["song_id"]
    words = await store.get_word_lyrics(song_id)
    assert words is not None
    assert (words.source, [w.text for w in words.word_items()]) == ("file", ["Paper", " lanterns"])
    assert not await store.get_melody(song_id)
    [first] = _first_runs(publisher)
    assert _param(first, "skip_melody") is False
