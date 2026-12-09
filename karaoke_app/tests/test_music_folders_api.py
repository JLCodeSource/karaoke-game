"""The music folders API (real Postgres): browse, add, remove, scan in the background, list files, import by id."""

import asyncio
import importlib
import time
from functools import partial
from pathlib import Path

import httpx
import pytest
from audio_fixtures import synth_wav
from conftest import HOST_SESSION
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from music_files import make_flac, make_wav
from sqlalchemy import text

import deps
from db import make_engine
from music_folders_routes import _existing_folder, _subfolders
from music_scan import OutsideFolderError

FOLDERS = "/api/v1/music/folders"
SOUND = synth_wav(1.0)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "music"
    make_wav(base / "Invented Band" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", sound=SOUND)
    make_flac(base / "Invented Band" / "orbit.flac", title="Quiet Orbit", artist="Night Choir", lyrics="[00:01.00]round")
    make_wav(base / "Jazz" / "harbour.wav", title="Glass Harbour", plain_lyrics="slow words", sound=SOUND)
    (base / ".hidden").mkdir()
    outside = tmp_path / "outside"
    make_wav(outside / "secret.wav", title="Secret", sound=SOUND)
    (base / "link").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("MUSIC_ROOT", str(base))
    return base


@pytest.fixture
def database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE music_folders, songs CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    monkeypatch.setenv("DATABASE_URL", database_url)
    return database_url


@pytest.fixture
def api(root: Path, database: str, client: TestClient) -> TestClient:
    del root, database  # the folder is mounted and the tables emptied before the app starts (client is built after)
    client.headers.update(HOST_SESSION)
    return client


def names(body: dict[str, list[dict[str, str]]]) -> list[str]:
    return [folder["name"] for folder in body["folders"]]


def listed_titles(api: TestClient, **params: str | int) -> list[str]:
    return [f["title"] for f in api.get("/api/v1/music/files", params=params).json()["files"]]


def scan(api: TestClient, **body: int) -> dict[str, object]:
    """Start a scan and wait for it to end: the job as the status route last reported it."""
    started = api.post("/api/v1/music/scan", json=body)
    assert started.status_code == 202
    for _ in range(300):
        job: dict[str, object] = api.get(f"/api/v1/music/scan/{started.json()['job_id']}").json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    pytest.fail("the scan did not finish")


def test_browse_lists_the_subfolders_under_the_root(api: TestClient) -> None:
    top = api.get("/api/v1/music/browse").json()
    assert names(top) == ["Invented Band", "Jazz"], "hidden folders and the link out of the root are left out"
    assert (top["path"], top["parent"]) == (".", None)
    inner = api.get("/api/v1/music/browse", params={"path": "Invented Band"}).json()
    assert (inner["path"], inner["parent"], inner["folders"]) == ("Invented Band", ".", [])


def test_browsing_and_managing_are_for_hosts(api: TestClient) -> None:
    anyone = {"Cookie": ""}
    assert api.get("/api/v1/music/browse", headers=anyone).status_code == 401
    assert api.post(FOLDERS, json={"path": "Jazz"}, headers=anyone).status_code == 401
    assert api.delete(f"{FOLDERS}/1", headers=anyone).status_code == 401
    assert api.post("/api/v1/music/scan", json={}, headers=anyone).status_code == 401
    assert api.post(FOLDERS, json={"path": "Jazz"}, headers={"Origin": "http://evil.example"}).status_code == 403


BAD_PATHS = ["../elsewhere", "Jazz/../../elsewhere", "/etc", "link", "link/inner", "a\0b"]


@pytest.mark.parametrize("path", BAD_PATHS)
def test_a_path_that_leaves_the_root_is_refused_everywhere(api: TestClient, path: str) -> None:
    assert api.get("/api/v1/music/browse", params={"path": path}).status_code == 400
    assert api.post(FOLDERS, json={"path": path}).status_code == 400
    assert api.get(FOLDERS).json()["folders"] == []


def test_adding_a_folder_that_is_not_there_or_not_a_folder(api: TestClient) -> None:
    assert api.post(FOLDERS, json={"path": "Nowhere"}).status_code == 404
    assert api.post(FOLDERS, json={"path": "Jazz/harbour.wav"}).status_code == 404


def test_add_list_and_remove_a_folder_without_touching_the_files(api: TestClient, root: Path) -> None:
    added = api.post(FOLDERS, json={"path": "Jazz"})
    assert added.status_code == 201
    folder = added.json()
    assert (folder["path"], folder["label"], folder["scan_status"], folder["file_count"]) == ("Jazz", "Jazz", "never", 0)
    assert folder["added_by"] == "Test host"
    assert api.post(FOLDERS, json={"path": "Jazz"}).status_code == 409
    renamed = api.post(FOLDERS, json={"path": "Invented Band", "label": "Mine"}).json()
    assert renamed["label"] == "Mine"
    assert api.get(FOLDERS).json() == {"configured": True, "folders": [folder, renamed]}, "sorted by label"
    scan(api)
    assert api.delete(f"{FOLDERS}/{folder['folder_id']}").status_code == 204
    assert api.delete(f"{FOLDERS}/{folder['folder_id']}").status_code == 404
    assert [f["folder_id"] for f in api.get(FOLDERS).json()["folders"]] == [renamed["folder_id"]]
    assert api.get("/api/v1/music/files", params={"folder_id": folder["folder_id"]}).json()["total"] == 0
    assert (root / "Jazz" / "harbour.wav").exists(), "removing a folder forgets it; the files stay"


def test_the_root_itself_is_a_folder_called_music(api: TestClient) -> None:
    assert api.post(FOLDERS, json={"path": "."}).json()["label"] == "Music"


def test_a_scan_runs_in_the_background_and_reports_what_it_did(api: TestClient) -> None:
    api.post(FOLDERS, json={"path": "Invented Band"})
    api.post(FOLDERS, json={"path": "Jazz"})
    job = scan(api)
    assert job["state"] == "done"
    assert (job["processed"], job["total"]) == (3, 3)
    assert job["counts"] == {"added": 3, "updated": 0, "unchanged": 0, "removed": 0}
    assert {f["scan_status"] for f in api.get(FOLDERS).json()["folders"]} == {"done"}
    assert scan(api)["counts"] == {"added": 0, "updated": 0, "unchanged": 3, "removed": 0}


def test_one_folder_can_be_rescanned_and_an_unknown_one_is_refused(api: TestClient) -> None:
    jazz = api.post(FOLDERS, json={"path": "Jazz"}).json()
    api.post(FOLDERS, json={"path": "Invented Band"})
    assert scan(api, folder_id=jazz["folder_id"])["counts"] == {"added": 1, "updated": 0, "unchanged": 0, "removed": 0}
    assert api.post("/api/v1/music/scan", json={"folder_id": 99999}).status_code == 404
    assert api.get("/api/v1/music/scan/nope").status_code == 404


def test_the_scan_never_follows_a_link_out_of_the_root(api: TestClient, root: Path) -> None:
    (root / "Jazz" / "escape.wav").symlink_to(root.parent / "outside" / "secret.wav")
    api.post(FOLDERS, json={"path": "Jazz"})
    scan(api)
    assert [f["path"] for f in api.get("/api/v1/music/files").json()["files"]] == ["harbour.wav"]


def test_files_are_listed_with_filters_and_pages(api: TestClient) -> None:
    api.post(FOLDERS, json={"path": "."})
    scan(api)
    titles = partial(listed_titles, api)

    everything = api.get("/api/v1/music/files").json()
    assert (everything["configured"], everything["total"], everything["page"], everything["page_size"]) == (True, 3, 1, 50)
    assert titles() == ["Glass Harbour", "Quiet Orbit", "Paper Lanterns"]
    assert titles(q="night choir") == ["Quiet Orbit"]
    assert titles(has_lyrics="true") == ["Glass Harbour", "Quiet Orbit"]
    assert titles(has_lyrics="false") == ["Paper Lanterns"]
    assert titles(imported="true") == []
    assert titles(imported="false") == ["Glass Harbour", "Quiet Orbit", "Paper Lanterns"]
    assert titles(page_size=2, page=2) == ["Paper Lanterns"]
    orbit = api.get("/api/v1/music/files", params={"q": "orbit"}).json()["files"][0]
    assert (orbit["path"], orbit["root_path"], orbit["lyrics"], orbit["lyrics_source"]) == (
        "Invented Band/orbit.flac",
        "Invented Band/orbit.flac",
        "synced",
        "embedded",
    )
    assert (orbit["song_id"], orbit["has_lyrics"], orbit["has_word_timing"], orbit["has_pitch"]) == (None, True, False, False)
    assert api.get("/api/v1/music/files", params={"page": 0}).status_code == 422


def test_files_say_what_timing_they_have_and_can_be_filtered_by_it(api: TestClient, root: Path) -> None:
    (root / "Jazz" / "harbour.txt").write_text("#TITLE:Glass Harbour\n#BPM:120\n: 0 4 0 Glass\n: 4 4 2 har\nE\n")
    api.post(FOLDERS, json={"path": "."})
    scan(api)
    titles = partial(listed_titles, api)

    [harbour] = api.get("/api/v1/music/files", params={"q": "harbour"}).json()["files"]
    assert (harbour["lyrics"], harbour["lyrics_source"]) == ("synced", "ultrastar file")
    assert (harbour["has_lyrics"], harbour["has_word_timing"], harbour["has_pitch"]) == (True, True, True)
    assert titles(has_pitch="true") == titles(has_word_timing="true") == ["Glass Harbour"]
    assert titles(has_pitch="false") == ["Quiet Orbit", "Paper Lanterns"]


def test_chosen_files_are_imported_by_id_and_remembered(api: TestClient) -> None:
    api.post(FOLDERS, json={"path": "Jazz"})
    scan(api)
    [file] = api.get("/api/v1/music/files").json()["files"]
    done = api.post("/api/v1/music/files/import", json={"ids": [file["file_id"], 424242]})
    assert done.status_code == 200
    imported, missing = done.json()["results"]
    assert (imported["file_id"], imported["status"]) == (file["file_id"], "imported")
    assert (missing["status"], missing["reason"]) == ("failed", "No such indexed file")
    listed = api.get("/api/v1/music/files", params={"imported": "true"}).json()["files"]
    assert [(f["file_id"], f["song_id"]) for f in listed] == [(file["file_id"], imported["song_id"])]
    again = api.post("/api/v1/music/files/import", json={"ids": [file["file_id"]]}).json()["results"][0]
    assert (again["status"], again["song_id"]) == ("already_there", imported["song_id"])


def test_a_file_swapped_for_a_link_out_of_the_root_is_not_imported(api: TestClient, root: Path) -> None:
    api.post(FOLDERS, json={"path": "Jazz"})
    scan(api)
    [file] = api.get("/api/v1/music/files").json()["files"]
    (root / "Jazz" / "harbour.wav").unlink()
    (root / "Jazz" / "harbour.wav").symlink_to(root.parent / "outside" / "secret.wav")
    [result] = api.post("/api/v1/music/files/import", json={"ids": [file["file_id"]]}).json()["results"]
    assert (result["status"], result["reason"]) == ("failed", "Not a path inside the music folder")


def test_files_have_their_path_in_the_folder_and_in_the_root(api: TestClient) -> None:
    api.post(FOLDERS, json={"path": "Jazz"})
    scan(api)
    [file] = api.get("/api/v1/music/files").json()["files"]
    assert (file["path"], file["root_path"]) == ("harbour.wav", "Jazz/harbour.wav")


def test_a_scan_that_was_running_when_the_app_stopped_is_marked_failed_on_start(
    root: Path, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del root

    async def interrupted() -> None:
        engine = make_engine(database)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("INSERT INTO music_folders (path, label, added_by, scan_status) VALUES (:p, :l, 'x', :s)"),
                    {"p": "Jazz", "l": "Jazz", "s": "scanning"},
                )
        finally:
            await engine.dispose()

    asyncio.run(interrupted())
    monkeypatch.setenv("DATABASE_URL", database)
    with TestClient(importlib.import_module("main").app) as restarted:
        assert [f["scan_status"] for f in restarted.get(FOLDERS).json()["folders"]] == ["failed"]


def test_without_a_music_root_there_are_no_folders(database: str, monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    del database
    monkeypatch.delenv("MUSIC_ROOT", raising=False)
    assert client.get(FOLDERS).json() == {"configured": False, "folders": []}
    assert client.get("/api/v1/music/files").json()["configured"] is False
    assert client.get("/api/v1/music/files").json()["total"] == 0
    assert client.get("/api/v1/music/browse", headers=HOST_SESSION).status_code == 404


def lrclib_has_timed_lyrics_for_lanterns(api: TestClient) -> list[str]:
    """Give the app a fake LRCLIB that times Paper Lanterns and knows no one else; the titles it is asked, in order."""
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        title = request.url.params["track_name"]
        asked.append(title)
        record = {"trackName": title, "artistName": "x", "duration": 1.0, "syncedLyrics": "[00:00.50]paper"}
        return httpx.Response(200, json=[record] if title == "Paper Lanterns" else [])

    assert isinstance(api.app, FastAPI)
    api.app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return asked


def test_a_lookup_adds_timed_lyrics_from_lrclib_to_files_that_lack_them(api: TestClient) -> None:
    asked = lrclib_has_timed_lyrics_for_lanterns(api)
    api.post(FOLDERS, json={"path": "."})
    scan(api)
    done = api.post("/api/v1/music/lookup", json={})
    assert done.status_code == 200
    assert done.json() == {"checked": 2, "found": 1, "remaining": 0, "failed": 0}
    assert sorted(asked) == ["Glass Harbour", "Paper Lanterns"], "the file with embedded timed lyrics is not asked about"
    [lanterns] = api.get("/api/v1/music/files", params={"q": "lanterns"}).json()["files"]
    assert (lanterns["has_lyrics"], lanterns["lyrics"], lanterns["lyrics_source"]) == (True, "synced", "lrclib")


def test_a_lookup_reports_failed_requests_and_tries_those_files_again(api: TestClient) -> None:
    def down(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    assert isinstance(api.app, FastAPI)
    api.app.dependency_overrides[deps.get_lookup_client] = lambda: httpx.AsyncClient(transport=httpx.MockTransport(down))
    api.post(FOLDERS, json={"path": "."})
    scan(api)
    outage = api.post("/api/v1/music/lookup", json={})
    assert outage.status_code == 200
    assert outage.json() == {"checked": 0, "found": 0, "remaining": 2, "failed": 2}

    asked = lrclib_has_timed_lyrics_for_lanterns(api)
    assert api.post("/api/v1/music/lookup", json={}).json() == {"checked": 2, "found": 1, "remaining": 0, "failed": 0}
    assert sorted(asked) == ["Glass Harbour", "Paper Lanterns"], "the outage was not remembered as not found"


def test_a_lookup_is_off_when_online_lookups_are_switched_off(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = lrclib_has_timed_lyrics_for_lanterns(api)
    monkeypatch.setenv("ENRICH_ONLINE", "0")
    api.post(FOLDERS, json={"path": "."})
    scan(api)
    assert api.post("/api/v1/music/lookup", json={}).status_code == 503
    assert asked == []


def test_a_lookup_of_an_unknown_folder_is_refused(api: TestClient) -> None:
    assert api.post("/api/v1/music/lookup", json={"folder_id": 424242}).status_code == 404


def test_the_guards_at_the_point_of_use_refuse_a_path_outside_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defence in depth: even if inside() were fooled, _existing_folder and _subfolders refuse a path outside the root."""
    base, elsewhere = tmp_path / "music", tmp_path / "elsewhere"
    base.mkdir()
    elsewhere.mkdir()
    with pytest.raises(OutsideFolderError):
        _subfolders(base, elsewhere)
    monkeypatch.setattr("music_folders_routes.inside", lambda _root, _relative: elsewhere)
    with pytest.raises(HTTPException) as refused:
        _existing_folder(base, "anything")
    assert refused.value.status_code == 400
