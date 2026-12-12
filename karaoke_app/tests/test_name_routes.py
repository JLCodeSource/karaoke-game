"""Naming songs with placeholder names, through the API (real Postgres, fake AcoustID and MusicBrainz)."""

import asyncio
import time
from pathlib import Path

import httpx
import pytest
from audio_fixtures import synth_wav
from conftest import HOST_SESSION
from fastapi import FastAPI
from fastapi.testclient import TestClient
from music_files import make_wav
from sqlalchemy import text

import deps
import name_finder
from app_settings import ACOUSTID_KEY, RENAMING, AppSettings
from db import make_engine, make_sessions
from name_finder import Fingerprint

SOUND = synth_wav(1.0)
PLAYLIST = "#EXTM3U\n#EXTINF:1,The Paper Lanterns - Blue Harbour\nTrack 01.wav\n"
RECORDING = {
    "id": "rec-9",
    "title": "Glass Tower",
    "length": 1000,
    "artist-credit": [{"name": "Marlow Quartet", "joinphrase": ""}],
}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "music"
    make_wav(base / "Disc" / "Track 01.wav", title="Track 01", artist="Unknown Artist", sound=SOUND)
    make_wav(base / "Disc" / "Track 02.wav", title="Track 02", artist="Unknown Artist", sound=SOUND)
    make_wav(base / "Disc" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", sound=SOUND)
    (base / "Disc" / "mix.m3u").write_text(PLAYLIST)
    monkeypatch.setenv("MUSIC_ROOT", str(base))
    monkeypatch.delenv("ACOUSTID_KEY", raising=False)
    monkeypatch.delenv("MUSIC_READ_ONLY", raising=False)
    return base


@pytest.fixture
def database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE music_folders, songs, host_actions, app_settings CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    monkeypatch.setenv("DATABASE_URL", database_url)
    return database_url


@pytest.fixture
def api(root: Path, database: str, client: TestClient) -> TestClient:
    del root, database
    client.headers.update(HOST_SESSION)
    folder = client.post("/api/v1/music/folders", json={"path": "Disc"}).json()["folder_id"]
    job = client.post("/api/v1/music/scan", json={"folder_id": folder}).json()["job_id"]
    for _ in range(300):
        if client.get(f"/api/v1/music/scan/{job}").json()["state"] != "running":
            break
        time.sleep(0.05)
    return client


def file_id(api: TestClient, path: str) -> int:
    files = api.get("/api/v1/music/files", params={"page_size": 100}).json()["files"]
    return int(next(f["file_id"] for f in files if f["path"] == path))


def disc(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "Disc").iterdir())


def asked_for(api: TestClient, path: str) -> dict[str, object]:
    found = api.get(f"/api/v1/music/files/{file_id(api, path)}/names")
    assert found.status_code == 200
    body: dict[str, object] = found.json()
    return body


async def fake_fingerprint(_path: Path, _binary: str = "fpcalc") -> Fingerprint:
    return Fingerprint(1, "AQAD")


def named(body: dict[str, object]) -> list[tuple[object, object, object]]:
    """(title, artist, source) of each candidate in an answer."""
    candidates = body["candidates"]
    assert isinstance(candidates, list)
    return [(c["title"], c["artist"], c["source"]) for c in candidates]


def lookups_use(api: TestClient, client: httpx.AsyncClient) -> None:
    assert isinstance(api.app, FastAPI)
    api.app.dependency_overrides[deps.get_lookup_client] = lambda: client


def test_the_library_lists_the_files_with_a_placeholder_name(api: TestClient) -> None:
    unknown = api.get("/api/v1/music/files", params={"name_unknown": "true"}).json()["files"]
    assert sorted(f["title"] for f in unknown) == ["Track 01", "Track 02"]
    assert all(f["name_unknown"] for f in unknown)
    known = api.get("/api/v1/music/files", params={"name_unknown": "false"}).json()["files"]
    assert [f["title"] for f in known] == ["Paper Lanterns"]


def test_candidates_come_from_the_playlist_beside_the_file(api: TestClient) -> None:
    body = asked_for(api, "Track 01.wav")
    assert body["candidates"] == [
        {"title": "Blue Harbour", "artist": "The Paper Lanterns", "source": "playlist", "score": 0.85, "length": 1.0}
    ]
    assert (body["online"], body["lookup_failed"], body["can_rename"]) == (False, False, False)
    assert asked_for(api, "Track 02.wav")["candidates"] == []


def test_candidates_also_come_from_the_fingerprint(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.acoustid.org":
            return httpx.Response(200, json={"status": "ok", "results": [{"score": 0.9, "recordings": [{"id": "rec-9"}]}]})
        return httpx.Response(200, json=RECORDING)

    monkeypatch.setenv("ACOUSTID_KEY", "app-key")
    monkeypatch.setattr(name_finder, "fingerprint_file", fake_fingerprint)
    lookups_use(api, httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    body = asked_for(api, "Track 02.wav")
    assert named(body) == [("Glass Tower", "Marlow Quartet", "fingerprint")]
    assert body["online"] is True


def test_the_key_stored_in_the_app_is_the_one_looked_up_with(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def store_key() -> None:
        engine = make_engine(database)
        try:
            await AppSettings(make_sessions(engine)).store_secret(ACOUSTID_KEY, "stored-key")
        finally:
            await engine.dispose()

    sent: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.acoustid.org":
            sent.append(request.content + request.url.query)
            return httpx.Response(200, json={"status": "ok", "results": []})
        return httpx.Response(200, json=RECORDING)

    monkeypatch.setenv("ACOUSTID_KEY", "env-key")
    monkeypatch.setattr(name_finder, "fingerprint_file", fake_fingerprint)
    asyncio.run(store_key())
    lookups_use(api, httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    assert asked_for(api, "Track 02.wav")["online"] is True
    assert b"client=stored-key" in sent[0]


def test_a_failed_lookup_is_reported_not_taken_for_no_match(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACOUSTID_KEY", "app-key")
    monkeypatch.setattr(name_finder, "fingerprint_file", fake_fingerprint)
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    lookups_use(api, down)
    body = asked_for(api, "Track 01.wav")
    assert body["lookup_failed"] is True
    assert named(body) == [("Blue Harbour", "The Paper Lanterns", "playlist")]


def test_candidates_come_from_the_playlist_in_the_files_own_subfolder(api: TestClient, root: Path) -> None:
    make_wav(root / "Disc" / "Sub" / "Track 09.wav", title="Track 09", artist="Unknown Artist", sound=SOUND)
    (root / "Disc" / "Sub" / "list.m3u").write_text("#EXTM3U\n#EXTINF:1,Marlow Quartet - Slow Tide\nTrack 09.wav\n")
    folder = api.get("/api/v1/music/folders").json()["folders"][0]["folder_id"]
    job = api.post("/api/v1/music/scan", json={"folder_id": folder}).json()["job_id"]
    for _ in range(300):
        if api.get(f"/api/v1/music/scan/{job}").json()["state"] != "running":
            break
        time.sleep(0.05)
    body = asked_for(api, "Sub/Track 09.wav")
    assert named(body) == [("Slow Tide", "Marlow Quartet", "playlist")]
    assert asked_for(api, "Track 01.wav")["candidates"] != body["candidates"], "the top folder's playlist is not used"


def test_choosing_a_name_stores_it_and_leaves_the_file_alone(api: TestClient, root: Path) -> None:
    before = disc(root)
    chosen = api.post(
        f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name",
        json={"title": "Blue Harbour", "artist": "The Paper Lanterns"},
    )
    assert chosen.status_code == 200
    assert (chosen.json()["title"], chosen.json()["artist"], chosen.json()["name_unknown"]) == (
        "Blue Harbour",
        "The Paper Lanterns",
        False,
    )
    assert disc(root) == before
    unknown = api.get("/api/v1/music/files", params={"name_unknown": "true"}).json()["files"]
    assert [f["title"] for f in unknown] == ["Track 02"]


def allow_renaming(database: str) -> None:
    async def store() -> None:
        engine = make_engine(database)
        try:
            await AppSettings(make_sessions(engine)).store_switch(RENAMING, on=True)
        finally:
            await engine.dispose()

    asyncio.run(store())


def test_renaming_the_file_needs_an_administrator_to_allow_it(api: TestClient, root: Path) -> None:
    before = disc(root)
    wanted = {"title": "Blue Harbour", "artist": "The Paper Lanterns", "rename": True}
    refused = api.post(f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name", json=wanted)
    assert refused.status_code == 409
    assert "Renaming files is off" in refused.json()["detail"]
    assert disc(root) == before
    assert asked_for(api, "Track 01.wav")["can_rename"] is False
    still = api.get("/api/v1/music/files", params={"name_unknown": "true"}).json()["files"]
    assert "Track 01" in [f["title"] for f in still], "a refused request stores nothing"


def test_allowing_it_on_the_admin_page_needs_no_environment_setting(api: TestClient, database: str) -> None:
    allow_renaming(database)
    assert asked_for(api, "Track 01.wav")["can_rename"] is True


def test_a_read_only_mount_wins_over_the_switch(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    allow_renaming(database)
    monkeypatch.setenv("MUSIC_READ_ONLY", "true")
    assert asked_for(api, "Track 01.wav")["can_rename"] is False


@pytest.fixture
def writable(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    del root  # asked for so that it runs first: it clears the setting
    monkeypatch.setenv("MUSIC_READ_ONLY", "false")


@pytest.mark.usefixtures("writable")
def test_renaming_the_file_changes_its_name_on_disk_and_is_logged(api: TestClient, root: Path) -> None:
    assert asked_for(api, "Track 01.wav")["can_rename"] is True
    wanted = {"title": "Blue Harbour", "artist": "The Paper Lanterns", "rename": True}
    done = api.post(f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name", json=wanted)
    assert done.status_code == 200
    assert (done.json()["path"], done.json()["renamed_from"]) == ("The Paper Lanterns - Blue Harbour.wav", "Track 01.wav")
    assert "The Paper Lanterns - Blue Harbour.wav" in disc(root)
    assert "Track 01.wav" not in disc(root)
    logged = [a for a in api.get("/api/v1/host-actions").json()["actions"] if a["action"] == "rename file"]
    assert [a["target"] for a in logged] == ["Disc/Track 01.wav -> Disc/The Paper Lanterns - Blue Harbour.wav"]


@pytest.mark.usefixtures("writable")
def test_a_name_that_is_taken_is_refused_and_nothing_changes(api: TestClient, root: Path) -> None:
    (root / "Disc" / "The Paper Lanterns - Blue Harbour.wav").write_bytes(b"someone else's")
    before = disc(root)
    wanted = {"title": "Blue Harbour", "artist": "The Paper Lanterns", "rename": True}
    refused = api.post(f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name", json=wanted)
    assert refused.status_code == 409
    assert "already" in refused.json()["detail"]
    assert disc(root) == before
    assert (root / "Disc" / "The Paper Lanterns - Blue Harbour.wav").read_bytes() == b"someone else's"


@pytest.mark.usefixtures("writable")
def test_undo_gives_the_file_its_old_name_back_while_that_name_is_free(api: TestClient, root: Path) -> None:
    wanted = {"title": "Blue Harbour", "artist": "The Paper Lanterns", "rename": True}
    done = api.post(f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name", json=wanted).json()
    taken = root / "Disc" / "Track 01.wav"
    taken.write_bytes(b"a new file with the old name")
    blocked = api.post(f"/api/v1/music/files/{done['file_id']}/name/undo")
    assert blocked.status_code == 409
    assert "The Paper Lanterns - Blue Harbour.wav" in disc(root)
    taken.unlink()
    undone = api.post(f"/api/v1/music/files/{done['file_id']}/name/undo")
    assert undone.status_code == 200
    assert (undone.json()["path"], undone.json()["renamed_from"]) == ("Track 01.wav", None)
    assert "Track 01.wav" in disc(root)
    assert "The Paper Lanterns - Blue Harbour.wav" not in disc(root)
    again = api.post(f"/api/v1/music/files/{done['file_id']}/name/undo")
    assert again.status_code == 409, "nothing left to undo"
    targets = [a["target"] for a in api.get("/api/v1/host-actions").json()["actions"] if a["action"] == "undo rename"]
    assert targets == ["Disc/The Paper Lanterns - Blue Harbour.wav -> Disc/Track 01.wav"]


def test_these_routes_are_for_hosts_and_know_their_files(api: TestClient) -> None:
    anyone = {"Cookie": ""}
    one = file_id(api, "Track 01.wav")
    assert api.get(f"/api/v1/music/files/{one}/names", headers=anyone).status_code == 401
    assert api.post(f"/api/v1/music/files/{one}/name", json={"title": "x", "artist": "y"}, headers=anyone).status_code == 401
    assert api.post(f"/api/v1/music/files/{one}/name/undo", headers=anyone).status_code == 401
    assert api.get("/api/v1/music/files/99999/names").status_code == 404
    assert api.post("/api/v1/music/files/99999/name", json={"title": "x", "artist": "y"}).status_code == 404
    empty = api.post(f"/api/v1/music/files/{one}/name", json={"title": " ", "artist": "y"})
    assert empty.status_code == 422


@pytest.mark.usefixtures("writable")
def test_a_name_with_nothing_to_call_the_file_is_refused_and_a_vanished_file_is_reported(api: TestClient, root: Path) -> None:
    one = file_id(api, "Track 01.wav")
    nothing = api.post(f"/api/v1/music/files/{one}/name", json={"title": "???", "artist": "x", "rename": True})
    assert nothing.status_code == 422
    (root / "Disc" / "Track 01.wav").unlink()
    gone = api.post(f"/api/v1/music/files/{one}/name", json={"title": "Blue Harbour", "artist": "x", "rename": True})
    assert gone.status_code == 404


@pytest.mark.usefixtures("writable")
def test_undo_is_refused_again_while_the_folder_is_read_only(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    wanted = {"title": "Blue Harbour", "artist": "The Paper Lanterns", "rename": True}
    done = api.post(f"/api/v1/music/files/{file_id(api, 'Track 01.wav')}/name", json=wanted).json()
    monkeypatch.setenv("MUSIC_READ_ONLY", "true")
    refused = api.post(f"/api/v1/music/files/{done['file_id']}/name/undo")
    assert refused.status_code == 409
    assert "read-only" in refused.json()["detail"]


def test_big_or_unreadable_playlists_in_the_folder_are_left_out(api: TestClient, root: Path) -> None:
    (root / "Disc" / "huge.m3u").write_text("#EXTM3U\n" + "x" * (name_finder.MAX_PLAYLIST_BYTES + 1))
    (root / "Disc" / "folder.m3u").mkdir()
    assert asked_for(api, "Track 01.wav")["candidates"], "the small playlist still counts"


@pytest.mark.usefixtures("writable")
def test_renaming_is_offered_only_where_the_files_own_folder_can_be_written(api: TestClient, root: Path) -> None:
    folder = root / "Disc"
    folder.chmod(0o555)
    try:
        assert asked_for(api, "Track 01.wav")["can_rename"] is False
    finally:
        folder.chmod(0o755)
